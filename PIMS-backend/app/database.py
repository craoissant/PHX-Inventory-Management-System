import json
import os
import re
from collections.abc import Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar

import asyncpg
from dotenv import load_dotenv

load_dotenv()

worker_env = ContextVar("worker_env", default=None)


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self.rows = iter(())
        self.rowcount = -1

    async def execute(self, query, parameters=()):
        # Only module-owned SQL is converted. Values are still bound separately.
        if isinstance(parameters, Mapping):
            values = []

            def bind(match):
                values.append(parameters[match[1]])
                return f"${len(values)}"

            statement = re.sub(r"%\((\w+)\)s", bind, query)
            parameters = values
        else:
            parts = query.split("%s")
            if len(parts) != len(parameters) + 1:
                raise ValueError("SQL placeholder count does not match parameters")
            statement = parts[0] + "".join(
                f"${index}{part}" for index, part in enumerate(parts[1:], start=1)
            )
        await self.connection.begin()
        prepared = await self.connection.raw.prepare(statement, name="")
        self.rows = iter(await prepared.fetch(*parameters))
        status = prepared.get_statusmsg().rsplit(" ", 1)[-1]
        self.rowcount = int(status) if status.isdecimal() else -1

    async def fetchone(self):
        row = next(self.rows, None)
        return tuple(row) if row is not None else None

    async def fetchall(self):
        return [tuple(row) for row in self.rows]


class Connection:
    def __init__(self, raw, *, readonly):
        self.raw = raw
        self.readonly = readonly
        self.transaction = None

    async def begin(self):
        if self.transaction is None:
            transaction = self.raw.transaction(readonly=self.readonly)
            await transaction.start()
            self.transaction = transaction

    @asynccontextmanager
    async def cursor(self):
        yield Cursor(self)

    async def commit(self):
        if self.transaction is not None:
            transaction, self.transaction = self.transaction, None
            await transaction.commit()

    async def rollback(self):
        if self.transaction is not None:
            transaction, self.transaction = self.transaction, None
            await transaction.rollback()


@asynccontextmanager
async def get_connection():
    env = worker_env.get()
    if env is None:
        raw = await asyncpg.connect(os.environ["DATABASE_URL"], timeout=10, command_timeout=15)
    else:
        database = env.HYPERDRIVE
        raw = await asyncpg.connect(
            host=database.host,
            port=int(database.port),
            user=database.user,
            password=database.password,
            database=database.database,
            ssl=False,
            timeout=10,
            command_timeout=15,
            statement_cache_size=0,
        )
    try:
        for data_type in ("json", "jsonb"):
            await raw.set_type_codec(
                data_type, schema="pg_catalog", encoder=json.dumps, decoder=json.loads,
            )
        connection = Connection(raw, readonly=env is not None and env.VALIDATION_ONLY == "true")
        try:
            yield connection
        except BaseException:
            await connection.rollback()
            raise
        else:
            await connection.commit()
    finally:
        await raw.close(timeout=5)
