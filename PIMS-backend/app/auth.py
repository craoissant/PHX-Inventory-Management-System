
import asyncio
import os
import time
from uuid import UUID

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.database import get_connection, worker_env


load_dotenv()


_local_url = os.getenv("SUPABASE_URL")
_jwks_client = jwt.PyJWKClient(f"{_local_url}/auth/v1/.well-known/jwks.json") if _local_url else None
_worker_keys = {}


async def _get_signing_key(token, issuer, *, worker):
    if not worker:
        return await asyncio.to_thread(_jwks_client.get_signing_key_from_jwt, token)

    from workers import fetch

    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    expires, keys = _worker_keys.get(issuer, (0, ()))
    if time.monotonic() < expires:
        for key in keys:
            if key.key_id == kid:
                return key

    try:
        async with asyncio.timeout(10):
            response = await fetch(f"{issuer}/.well-known/jwks.json")
            if not response.ok:
                raise jwt.PyJWKClientError("Could not retrieve Supabase signing keys")
            keys = jwt.PyJWKSet.from_json(await response.text()).keys
    except Exception as error:
        raise jwt.PyJWKClientError("Could not retrieve Supabase signing keys") from error

    keys = [key for key in keys if key.public_key_use in ("sig", None) and key.key_id]
    _worker_keys[issuer] = (time.monotonic() + 300, keys)
    for key in keys:
        if key.key_id == kid:
            return key
    raise jwt.PyJWKClientError("No matching Supabase signing key")


security = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
):
    token = credentials.credentials
    env = worker_env.get()
    issuer = f"{env.SUPABASE_URL if env is not None else _local_url}/auth/v1"

    total_start = time.perf_counter()

    # 1. Retrieve signing key
    jwks_start = time.perf_counter()

    try:
        signing_key = await _get_signing_key(token, issuer, worker=env is not None)

        jwks_time = time.perf_counter() - jwks_start

        # 2. Verify JWT
        jwt_start = time.perf_counter()

        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256", "ES256"],
            issuer=issuer,
            audience="authenticated",
        )

        jwt_time = time.perf_counter() - jwt_start

    except jwt.PyJWTError as error:
        print("JWT validation error:", type(error).__name__, str(error))

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        )

    auth_user_id = payload.get("sub")

    if not auth_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has no user ID",
        )

    try:
        auth_user_uuid = UUID(auth_user_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID in authentication token",
        )

    # 3. Acquire database connection
    connection_start = time.perf_counter()

    connection_context = get_connection()

    async with connection_context as connection:

        connection_time = time.perf_counter() - connection_start

        # 4. Execute profile query
        query_start = time.perf_counter()

        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT
                    p.person_id,
                    p.first_name,
                    p.last_name,
                    p.system_role,
                    p.team_id,
                    t.team_code
                FROM people p
                LEFT JOIN teams t ON t.team_id = p.team_id AND t.active = TRUE
                WHERE p.auth_user_id = %s
                  AND p.active = TRUE
                """,
                (auth_user_uuid,),
            )

            person = await cursor.fetchone()

        query_time = time.perf_counter() - query_start

    total_time = time.perf_counter() - total_start

    print(
        "AUTH_TIMING | "
        f"JWKS: {jwks_time * 1000:.2f}ms | "
        f"JWT: {jwt_time * 1000:.2f}ms | "
        f"DB connection: {connection_time * 1000:.2f}ms | "
        f"Profile query: {query_time * 1000:.2f}ms | "
        f"Total: {total_time * 1000:.2f}ms"
    )

    if not person:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated user is not a PIMS user",
        )

    return {
        "person_id": str(person[0]),
        "first_name": person[1],
        "last_name": person[2],
        "system_role": person[3],
        "team_id": str(person[4]) if person[4] else None,
        "team_code": person[5],
    }


def require_role(*allowed_roles):
    async def role_checker(current_user=Depends(get_current_user)):
        if current_user["system_role"] not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action",
            )

        return current_user

    return role_checker
