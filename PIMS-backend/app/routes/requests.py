
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth import get_current_user
from app.database import get_connection
from app.services.asset_handover import perform_asset_handovers
from app.schemas.request import (
    AssetCheckoutDeclare,
    AssetPickupFinish,
    AssetItemDecision,
    AssetBulkDecision,
    AssetRequestCancel,
    AssetRequestCreate,
    AssetReturnVerify,
    RequestItemResponse,
    RequestResponse,
    RequestDetailItemResponse,
    RequestDetailResponse,
)


router = APIRouter(
    prefix="/api/requests",
    tags=["Requests"],
)


# ============================================================
# SHARED HELPERS
# ============================================================

async def _recalculate_request_statuses(cursor, request_ids):
    await cursor.execute(
        """
        WITH statuses AS (
            SELECT selected.request_id,
                   CASE
                       WHEN count(*) FILTER (WHERE ri.approval_status = 'PENDING') > 0 THEN 'PENDING'
                       WHEN count(*) FILTER (WHERE ri.approval_status = 'APPROVED') > 0 THEN 'APPROVED'
                       ELSE 'REJECTED'
                   END AS status
            FROM unnest(%s::uuid[]) AS selected(request_id)
            LEFT JOIN request_items ri ON ri.request_id = selected.request_id
            GROUP BY selected.request_id
        )
        UPDATE requests r
        SET status = (jsonb_populate_record(NULL::requests, jsonb_build_object('status', s.status))).status,
            updated_at = now()
        FROM statuses s WHERE r.request_id = s.request_id
        RETURNING r.request_id, r.status
        """,
        (request_ids,),
    )
    return {str(row[0]): row[1] for row in await cursor.fetchall()}


async def _apply_item_decision(
    cursor,
    request_id,
    items,
    decision,
    decision_maker_id,
    notes,
    *,
    recalculate=True,
):
    """
    Apply a decision to selected request items.

    When approving:
      1. Approve the selected items.
      2. Reject matching pending items in other pending requests.
      3. Recalculate every affected request status.

    Only conflicting items are rejected. Unrelated items in those
    requests remain unchanged.

    Must be called inside the caller's database transaction.
    """

    if not items:
        raise HTTPException(
            status_code=400,
            detail="No request items were selected",
        )

    selected_item_ids = [item[0] for item in items]
    selected_asset_ids = list({item[1] for item in items})

    item_placeholders = ", ".join(
        ["%s"] * len(selected_item_ids)
    )

    await cursor.execute(
        f"""
        UPDATE request_items
        SET
            approval_status = %s,
            approved_by = %s,
            approved_at = now(),
            decision_notes = %s
        WHERE request_id = %s
          AND request_item_id IN ({item_placeholders})
          AND approval_status = 'PENDING'
        """,
        (
            decision,
            decision_maker_id,
            notes,
            request_id,
            *selected_item_ids,
        ),
    )

    items_decided = cursor.rowcount

    conflicting_items_rejected = 0
    conflicting_request_ids = set()

    # --------------------------------------------------------
    # Automatically reject conflicts only when approving.
    # --------------------------------------------------------

    if decision == "APPROVED":

        asset_placeholders = ", ".join(
            ["%s"] * len(selected_asset_ids)
        )

        await cursor.execute(
            f"""
            SELECT
                ri.request_item_id,
                ri.request_id
            FROM request_items ri
            JOIN requests r
                ON r.request_id = ri.request_id
            WHERE ri.asset_id IN ({asset_placeholders})
              AND ri.request_id != %s
              AND ri.approval_status = 'PENDING'
              AND r.status = 'PENDING'
            ORDER BY ri.request_id, ri.request_item_id
            FOR UPDATE OF ri
            """,
            (
                *selected_asset_ids,
                request_id,
            ),
        )

        conflicting_items = await cursor.fetchall()

        if conflicting_items:

            conflicting_item_ids = [
                row[0] for row in conflicting_items
            ]

            conflicting_request_ids = {
                row[1] for row in conflicting_items
            }

            conflict_placeholders = ", ".join(
                ["%s"] * len(conflicting_item_ids)
            )

            await cursor.execute(
                f"""
                UPDATE request_items
                SET
                    approval_status = 'REJECTED',
                    approved_by = %s,
                    approved_at = now(),
                    decision_notes = %s
                WHERE request_item_id IN ({conflict_placeholders})
                  AND approval_status = 'PENDING'
                """,
                (
                    decision_maker_id,
                    (
                        "Automatically rejected because this asset "
                        "was approved for another request."
                    ),
                    *conflicting_item_ids,
                ),
            )

            conflicting_items_rejected = cursor.rowcount

    new_request_status = None
    if recalculate:
        statuses = await _recalculate_request_statuses(cursor, [request_id, *conflicting_request_ids])
        new_request_status = statuses[str(request_id)]

    return {
        "items_decided": items_decided,
        "conflicting_items_rejected": conflicting_items_rejected,
        "request_status": new_request_status,
    }


# ============================================================
# GET ALL REQUESTS
# ============================================================

REQUEST_SELECT = """
SELECT
    r.request_id,
    r.requested_by,
    p.first_name,
    p.last_name,
    r.status,
    r.purpose,
    r.needed_from,
    r.needed_until,
    r.request_type,
    r.requested_kit_id,
    r.decided_by,
    r.decided_at,
    r.decision_notes,
    r.created_at,
    r.updated_at
FROM requests r
JOIN people p
    ON p.person_id = r.requested_by
"""
REQUEST_ITEM_SELECT = """
SELECT
    ri.request_id,
    ri.request_item_id,
    ri.asset_id,
    a.asset_code,
    a.name,
    ri.item_status,
    ri.notes,
    ri.taken_at,
    ri.taken_verified_by,
    ri.taken_verified_at,
    ri.returned_at,
    ri.return_verified_by,
    ri.return_verified_at,
    ri.approval_status,
    ri.approved_by,
    ri.approved_at,
    ri.decision_notes,
    a.responsible_person_id,
    CONCAT(
        rp.first_name,
        ' ',
        rp.last_name
    ) AS responsible_person_name,
    COALESCE(k.is_general, FALSE) AS is_general_kit
FROM request_items ri
JOIN assets a
    ON a.asset_id = ri.asset_id
LEFT JOIN kits k ON k.kit_id = a.kit_id
LEFT JOIN people rp
    ON rp.person_id = a.responsible_person_id
"""

OWN_REQUEST = "r.requested_by = %(person)s"
HISTORY_VISIBLE = """
(
    r.created_at >= COALESCE(
        (SELECT archived_before FROM public.request_history_archive),
        '-infinity'::timestamptz
    )
    OR r.status NOT IN ('COMPLETED', 'CANCELLED', 'REJECTED', 'FULFILLED')
    OR EXISTS (
        SELECT 1 FROM request_items ri
        WHERE ri.request_id = r.request_id
          AND ri.item_status IN ('TAKEN', 'RETURNED', 'MISSING')
          AND ri.return_verified_at IS NULL
    )
)
"""
MANAGER_VISIBILITY = """
r.requested_by = %(person)s
    OR EXISTS (
        SELECT 1
        FROM request_items ri
        JOIN assets a
            ON a.asset_id = ri.asset_id
        LEFT JOIN kits k
            ON k.kit_id = a.kit_id
        WHERE ri.request_id = r.request_id
          AND (
              a.responsible_person_id = %(person)s
              OR (
                  r.status = 'RETURN_PENDING'
                  AND ri.item_status IN ('RETURNED', 'MISSING')
                  AND COALESCE(k.is_general, FALSE) = TRUE
              )
          )
    )
"""
CHECKOUT_ACTION = """
EXISTS (
    SELECT 1 FROM request_items ri JOIN assets a ON a.asset_id = ri.asset_id
    WHERE ri.request_id = r.request_id AND ri.approval_status = 'APPROVED'
      AND ((r.status IN ('APPROVED','CHECKED_OUT','RETURN_PENDING') AND ri.item_status = 'REQUESTED')
        OR (r.status IN ('CHECKED_OUT','RETURN_PENDING') AND ri.item_status = 'TAKEN'))
)
"""
REVIEW_ACTION = """
r.requested_by <> %(person)s AND EXISTS (
    SELECT 1 FROM request_items ri
    JOIN assets a ON a.asset_id = ri.asset_id
    LEFT JOIN kits k ON k.kit_id = a.kit_id
    WHERE ri.request_id = r.request_id AND (
        (r.status = 'PENDING' AND ri.approval_status = 'PENDING'
         AND (%(elevated)s OR a.responsible_person_id = %(person)s))
        OR
        (r.status = 'RETURN_PENDING' AND ri.approval_status = 'APPROVED'
         AND ri.item_status IN ('RETURNED', 'MISSING')
         AND (%(elevated)s OR a.responsible_person_id = %(person)s OR COALESCE(k.is_general, FALSE)))
    )
)
"""


def _request_visibility(person):
    role = person["system_role"]
    if role == "USER":
        return OWN_REQUEST
    if role == "MANAGER":
        return MANAGER_VISIBILITY
    if role in {"ADMIN", "DEVELOPER"}:
        return "TRUE"
    raise HTTPException(403, "Invalid system role")


async def _read_requests(person, condition, *, limit=None, before_created_at=None, before_id=None):
    params = {
        "person": person["person_id"],
        "elevated": person["system_role"] in {"ADMIN", "DEVELOPER"},
    }
    paging = ""
    if limit is not None:
        if (before_created_at is None) != (before_id is None):
            raise HTTPException(422, "Both cursor fields are required")
        if before_id is not None:
            condition = f"({condition}) AND (r.created_at, r.request_id) < (%(before_time)s, %(before_id)s)"
            params.update(before_time=before_created_at, before_id=before_id)
        paging = ", r.request_id DESC LIMIT %(limit)s"
        params["limit"] = limit

    async with get_connection() as connection:
        async with connection.cursor() as cursor:
            # Conditions and ordering are module-owned SQL. All values are bound.
            await cursor.execute(
                REQUEST_SELECT + f" WHERE {condition} ORDER BY r.created_at DESC" + paging,
                params,
            )
            request_rows = await cursor.fetchall()
            if not request_rows:
                return []
            await cursor.execute(
                REQUEST_ITEM_SELECT + " WHERE ri.request_id = ANY(%s) ORDER BY ri.request_id, a.asset_code",
                ([row[0] for row in request_rows],),
            )
            item_rows = await cursor.fetchall()


    items_by_request = {}

    for row in item_rows:
        request_id = row[0]

        if request_id not in items_by_request:
            items_by_request[request_id] = []

        items_by_request[request_id].append(
            RequestDetailItemResponse(
                request_item_id=row[1],
                asset_id=row[2],
                asset_code=row[3],
                asset_name=row[4],
                item_status=row[5],
                notes=row[6],
                taken_at=row[7],
                taken_verified_by=row[8],
                taken_verified_at=row[9],
                returned_at=row[10],
                return_verified_by=row[11],
                return_verified_at=row[12],
                approval_status=row[13],
                approved_by=row[14],
                approved_at=row[15],
                decision_notes=row[16],
                responsible_person_id=row[17],
                responsible_person_name=row[18],
                is_general_kit=row[19],
            )
        )

    return [
        RequestDetailResponse(
            request_id=row[0],
            requested_by=row[1],
            requester_name=f"{row[2]} {row[3]}",
            status=row[4],
            purpose=row[5],
            needed_from=row[6],
            needed_until=row[7],
            request_type=row[8],
            requested_kit_id=row[9],
            decided_by=row[10],
            decided_at=row[11],
            decision_notes=row[12],
            created_at=row[13],
            updated_at=row[14],
            items=items_by_request.get(row[0], []),
        )
        for row in request_rows
    ]


# ============================================================
# GET REQUEST DETAIL
# ============================================================

@router.get("", response_model=list[RequestDetailResponse])
async def get_requests(current_user=Depends(get_current_user)):
    return await _read_requests(current_user, _request_visibility(current_user))


@router.get("/equipment")
async def request_equipment(current_user=Depends(get_current_user)):
    _request_visibility(current_user)
    async with get_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                WITH kit_choices AS (
                    SELECT k.kit_id, k.kit_code, k.kit_name
                    FROM kits k JOIN teams t ON t.team_id = k.team_id
                ),
                equipment AS (
                    SELECT a.asset_id, a.asset_code, a.name, a.make, a.model,
                           a.serial_number, a.asset_type, a.kit_id,
                           a.status = 'AVAILABLE'
                               AND a.current_possession_id IS DISTINCT FROM %s AS eligible
                    FROM assets a
                    JOIN teams t ON t.team_id = a.team_id
                    JOIN kit_choices k ON k.kit_id = a.kit_id
                )
                SELECT jsonb_build_object(
                    'kits', COALESCE((
                        SELECT jsonb_agg(to_jsonb(k) ORDER BY k.kit_code, k.kit_id)
                        FROM kit_choices k
                    ), '[]'::jsonb),
                    'assets', COALESCE((
                        SELECT jsonb_agg(to_jsonb(a) ORDER BY a.asset_code)
                        FROM equipment a
                    ), '[]'::jsonb)
                )
                """,
                (current_user["person_id"],),
            )
            return (await cursor.fetchone())[0]


@router.get("/action-summary")
async def action_summary(current_user=Depends(get_current_user)):
    _request_visibility(current_user)
    async with get_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM requests r JOIN people p ON p.person_id = r.requested_by "
                + f"WHERE {OWN_REQUEST} AND {CHECKOUT_ACTION})",
                {"person": current_user["person_id"]},
            )
            return {"has_checkout_actions": (await cursor.fetchone())[0]}


@router.get("/my-actions", response_model=list[RequestDetailResponse])
async def my_actions(current_user=Depends(get_current_user)):
    _request_visibility(current_user)
    return await _read_requests(current_user, f"{OWN_REQUEST} AND {CHECKOUT_ACTION}")


@router.get("/review-queue", response_model=list[RequestDetailResponse])
async def review_queue(current_user=Depends(get_current_user)):
    if current_user["system_role"] == "USER":
        raise HTTPException(403, "Review access required")
    visibility = _request_visibility(current_user)
    return await _read_requests(current_user, f"({visibility}) AND ({REVIEW_ACTION})")


@router.get("/pickup-outcomes")
async def pickup_outcomes(current_user=Depends(get_current_user)):
    role = current_user["system_role"]
    if role not in {"MANAGER", "ADMIN", "DEVELOPER"}:
        raise HTTPException(403, "Review access required")

    async with get_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT r.request_id, p.first_name, p.last_name,
                       a.asset_code, a.name, ri.pickup_declined_at
                FROM request_items ri
                JOIN requests r ON r.request_id = ri.request_id
                JOIN people p ON p.person_id = r.requested_by
                JOIN assets a ON a.asset_id = ri.asset_id
                WHERE ri.item_status = 'NOT_TAKEN'
                  AND (
                      %s OR EXISTS (
                          SELECT 1 FROM request_items related
                          JOIN assets related_asset ON related_asset.asset_id = related.asset_id
                          WHERE related.request_id = r.request_id
                            AND (related.approved_by = %s OR related_asset.responsible_person_id = %s)
                      )
                  )
                ORDER BY ri.pickup_declined_at DESC, ri.request_item_id DESC
                LIMIT 30
                """,
                (role in {"ADMIN", "DEVELOPER"}, current_user["person_id"], current_user["person_id"]),
            )
            return [
                {
                    "request_id": request_id,
                    "requester_name": f"{first_name} {last_name}".strip(),
                    "asset_code": asset_code,
                    "asset_name": asset_name,
                    "recorded_at": recorded_at,
                }
                for request_id, first_name, last_name, asset_code, asset_name, recorded_at in await cursor.fetchall()
            ]


@router.get("/history")
async def request_history(
    limit: int = Query(15, ge=1, le=100),
    before_created_at: datetime | None = None,
    before_id: UUID | None = None,
    current_user=Depends(get_current_user),
):
    _request_visibility(current_user)
    items = await _read_requests(
        current_user, f"{OWN_REQUEST} AND {HISTORY_VISIBLE}", limit=limit + 1,
        before_created_at=before_created_at, before_id=before_id,
    )
    visible = items[:limit]
    next_cursor = None
    if len(items) > limit:
        last = visible[-1]
        next_cursor = {"before_created_at": last.created_at, "before_id": last.request_id}
    return {"items": visible, "next_cursor": next_cursor}


@router.get("/dashboard-summary")
async def dashboard_summary(current_user=Depends(get_current_user)):
    if current_user["system_role"] == "USER":
        raise HTTPException(403, "Review access required")
    visibility = _request_visibility(current_user)
    async with get_connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                f"""
                WITH visible AS (
                    SELECT r.request_id, r.status, r.purpose, r.created_at,
                           p.first_name || ' ' || p.last_name AS requester_name,
                           ({REVIEW_ACTION}) AS actionable,
                           row_number() OVER (
                               PARTITION BY r.status ORDER BY r.created_at DESC, r.request_id DESC
                           ) AS position
                    FROM requests r JOIN people p ON p.person_id = r.requested_by
                    WHERE {visibility}
                )
                SELECT COUNT(*), COUNT(*) FILTER (WHERE actionable),
                       COUNT(*) FILTER (WHERE status = 'PENDING'),
                       COUNT(*) FILTER (WHERE status = 'APPROVED'),
                       COALESCE(jsonb_agg(
                           jsonb_build_object('request_id', request_id, 'requester_name', requester_name,
                                              'purpose', purpose, 'created_at', created_at)
                           ORDER BY created_at DESC, request_id DESC
                       ) FILTER (WHERE status = 'PENDING' AND position <= 5), '[]'::jsonb),
                       COALESCE(jsonb_agg(
                           jsonb_build_object('request_id', request_id, 'requester_name', requester_name,
                                              'purpose', purpose, 'created_at', created_at)
                           ORDER BY created_at DESC, request_id DESC
                       ) FILTER (WHERE status = 'APPROVED' AND position <= 5), '[]'::jsonb)
                FROM visible
                """,
                {"person": current_user["person_id"],
                 "elevated": current_user["system_role"] in {"ADMIN", "DEVELOPER"}},
            )
            total, review_count, pending_count, approved_count, pending, approved = await cursor.fetchone()
    return {
        "total": total, "review_count": review_count,
        "pending": {"count": pending_count, "items": pending},
        "approved": {"count": approved_count, "items": approved},
    }


@router.get("/{request_id}")
async def get_request(
    request_id: str,
    current_user=Depends(get_current_user),
):
    person_id = current_user["person_id"]
    system_role = current_user["system_role"]

    async with get_connection() as connection:
        async with connection.cursor() as cursor:

            await cursor.execute(
                """
                SELECT
                    r.request_id,
                    r.requested_by,
                    p.first_name,
                    p.last_name,
                    r.status,
                    r.purpose,
                    r.needed_from,
                    r.needed_until,
                    r.request_type,
                    r.requested_kit_id,
                    r.decided_by,
                    r.decided_at,
                    r.decision_notes,
                    r.created_at,
                    r.updated_at
                FROM requests r
                JOIN people p
                    ON p.person_id = r.requested_by
                WHERE r.request_id = %s
                """,
                (request_id,),
            )

            request_row = await cursor.fetchone()

            if not request_row:
                raise HTTPException(
                    status_code=404,
                    detail="Request not found",
                )

            requested_by = str(request_row[1])
            request_status = request_row[4]
            person_id_str = str(person_id)

            # ------------------------------------------------
            # REQUEST VISIBILITY
            # ------------------------------------------------

            if system_role == "USER":

                if requested_by != person_id_str:
                    raise HTTPException(
                        status_code=403,
                        detail="You do not have access to this request",
                    )

            elif system_role == "MANAGER":

                if requested_by != person_id_str:
                    await cursor.execute(
                        """
                        SELECT 1
                        FROM request_items ri
                        JOIN assets a
                            ON a.asset_id = ri.asset_id
                        LEFT JOIN kits k
                            ON k.kit_id = a.kit_id
                        WHERE ri.request_id = %s
                          AND (
                              a.responsible_person_id = %s
                              OR (
                                  %s = 'RETURN_PENDING'
                                  AND ri.item_status IN ('RETURNED', 'MISSING')
                                  AND COALESCE(k.is_general, FALSE) = TRUE
                              )
                          )
                        LIMIT 1
                        """,
                        (
                            request_id,
                            person_id,
                            request_status,
                        ),
                    )

                    if not await cursor.fetchone():
                        raise HTTPException(
                            status_code=403,
                            detail="You do not have access to this request",
                        )

            elif system_role not in {"ADMIN", "DEVELOPER"}:
                raise HTTPException(
                    status_code=403,
                    detail="Invalid system role",
                )

            # ------------------------------------------------
            # REQUEST ITEMS
            # ------------------------------------------------

            await cursor.execute(
                """
                SELECT
                    ri.request_item_id,
                    ri.asset_id,
                    a.asset_code,
                    a.name,
                    ri.item_status,
                    ri.notes,
                    ri.taken_at,
                    ri.taken_verified_by,
                    ri.taken_verified_at,
                    ri.returned_at,
                    ri.return_verified_by,
                    ri.return_verified_at,
                    ri.approval_status,
                    ri.approved_by,
                    ri.approved_at,
                    ri.decision_notes,
                    a.responsible_person_id,
                    CONCAT(
                        rp.first_name,
                        ' ',
                        rp.last_name
                    ) AS responsible_person_name,
                    COALESCE(k.is_general, FALSE) AS is_general_kit
                FROM request_items ri
                JOIN assets a
                    ON a.asset_id = ri.asset_id
                LEFT JOIN kits k ON k.kit_id = a.kit_id
                LEFT JOIN people rp
                    ON rp.person_id = a.responsible_person_id
                WHERE ri.request_id = %s
                ORDER BY a.asset_code
                """,
                (request_id,),
            )

            item_rows = await cursor.fetchall()

    items = [
        RequestDetailItemResponse(
            request_item_id=row[0],
            asset_id=row[1],
            asset_code=row[2],
            asset_name=row[3],
            item_status=row[4],
            notes=row[5],
            taken_at=row[6],
            taken_verified_by=row[7],
            taken_verified_at=row[8],
            returned_at=row[9],
            return_verified_by=row[10],
            return_verified_at=row[11],
            approval_status=row[12],
            approved_by=row[13],
            approved_at=row[14],
            decision_notes=row[15],
            responsible_person_id=row[16],
            responsible_person_name=row[17],
            is_general_kit=row[18],
        )
        for row in item_rows
    ]

    return RequestDetailResponse(
        request_id=request_row[0],
        requested_by=request_row[1],
        requester_name=f"{request_row[2]} {request_row[3]}",
        status=request_row[4],
        purpose=request_row[5],
        needed_from=request_row[6],
        needed_until=request_row[7],
        request_type=request_row[8],
        requested_kit_id=request_row[9],
        decided_by=request_row[10],
        decided_at=request_row[11],
        decision_notes=request_row[12],
        created_at=request_row[13],
        updated_at=request_row[14],
        items=items,
    )


# ============================================================
# CREATE REQUEST
# ============================================================

def _request_creation_response(row, items):
    return RequestResponse(
        request_id=row[0],
        requested_by=row[1],
        status=row[2],
        purpose=row[3],
        needed_from=row[4],
        needed_until=row[5],
        request_type=row[6],
        requested_kit_id=row[7],
        items=[
            RequestItemResponse(request_item_id=item_id, asset_id=asset_id, item_status=item_status)
            for item_id, asset_id, item_status in items
        ],
    )


async def _find_submission(cursor, requester_id, request, asset_ids):
    # Serialize retries of the same submission, including while the first write is in flight.
    await cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"request-submission:{requester_id}:{request.submission_id}",),
    )
    await cursor.execute(
        """
        SELECT request_id, requested_by, status, purpose, needed_from, needed_until,
               request_type, requested_kit_id
        FROM requests WHERE requested_by = %s AND submission_id = %s
        FOR KEY SHARE
        """,
        (requester_id, request.submission_id),
    )
    existing = await cursor.fetchone()
    if existing is None:
        return None

    await cursor.execute(
        "SELECT request_item_id, asset_id, item_status FROM request_items WHERE request_id = %s",
        (existing[0],),
    )
    items = await cursor.fetchall()
    if (
        (existing[3], existing[4], existing[5], existing[7])
        != (request.purpose, request.needed_from, request.needed_until, request.requested_kit_id)
        or {item[1] for item in items} != asset_ids
    ):
        raise HTTPException(409, "This submission was already used for different request details.")
    return _request_creation_response(existing, items)


@router.post(
    "",
    response_model=RequestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_request(
    request: AssetRequestCreate,
    current_user=Depends(get_current_user),
):
    requester_id = current_user["person_id"]
    asset_ids = set(request.asset_ids)
    if not asset_ids:
        raise HTTPException(400, "Request must contain at least one asset.")

    async with get_connection() as connection:
        async with connection.cursor() as cursor:
            if request.submission_id is not None:
                existing = await _find_submission(cursor, requester_id, request, asset_ids)
                if existing is not None:
                    return existing

            if request.requested_kit_id:
                await cursor.execute(
                    "SELECT kit_id FROM kits WHERE kit_id = %s AND active = TRUE",
                    (request.requested_kit_id,),
                )
                if not await cursor.fetchone():
                    raise HTTPException(400, "Requested kit does not exist or is inactive")

            await cursor.execute(
                """
                SELECT asset_code, status, current_possession_id
                FROM assets
                WHERE asset_id = ANY(%s::uuid[])
                ORDER BY asset_id
                FOR SHARE
                """,
                (list(asset_ids),),
            )
            assets = await cursor.fetchall()
            if len(assets) != len(asset_ids):
                raise HTTPException(400, "One or more requested assets do not exist")
            for asset_code, asset_status, possession_id in assets:
                if str(possession_id) == str(requester_id):
                    raise HTTPException(400, f"Asset {asset_code} is already in your possession.")
                if asset_status != "AVAILABLE":
                    raise HTTPException(409, f"Asset {asset_code} is no longer available. Refresh and update your selection.")

            await cursor.execute(
                """
                INSERT INTO requests (
                    requested_by, status, purpose, needed_from, needed_until, request_type,
                    requested_kit_id, submission_id
                )
                VALUES (%s, 'PENDING', %s, %s, %s, %s, %s, %s)
                RETURNING request_id, requested_by, status, purpose, needed_from, needed_until,
                          request_type, requested_kit_id
                """,
                (
                    requester_id, request.purpose, request.needed_from, request.needed_until,
                    "KIT" if request.requested_kit_id else "ASSETS",
                    request.requested_kit_id, request.submission_id,
                ),
            )
            created_request = await cursor.fetchone()
            await cursor.execute(
                """
                INSERT INTO request_items (request_id, asset_id, item_status, approval_status)
                SELECT %s, asset_id, 'REQUESTED', 'PENDING'
                FROM unnest(%s::uuid[]) AS selected(asset_id)
                RETURNING request_item_id, asset_id, item_status
                """,
                (created_request[0], list(asset_ids)),
            )
            response = _request_creation_response(created_request, await cursor.fetchall())
        await connection.commit()
    return response


# ============================================================
# CANCEL REQUEST
# ============================================================

@router.post("/{request_id}/cancel")
async def cancel_request(
    request_id: str,
    request: AssetRequestCancel,
    current_user=Depends(get_current_user),
):
    requester_id = current_user["person_id"]

    async with get_connection() as connection:
        async with connection.cursor() as cursor:

            await cursor.execute(
                """
                SELECT
                    status,
                    requested_by
                FROM requests
                WHERE request_id = %s
                FOR UPDATE
                """,
                (request_id,),
            )

            existing_request = await cursor.fetchone()

            if not existing_request:
                raise HTTPException(
                    status_code=404,
                    detail="Request not found",
                )

            current_status = existing_request[0]
            requested_by = str(existing_request[1])

            if current_status != "PENDING":
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Only PENDING requests can be cancelled. "
                        f"Current status: {current_status}"
                    ),
                )

            if requested_by != str(requester_id):
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Only the person who created the "
                        "request can cancel it"
                    ),
                )

            await cursor.execute(
                """
                UPDATE requests
                SET
                    status = 'CANCELLED',
                    decided_by = %s,
                    decided_at = now(),
                    decision_notes = %s,
                    updated_at = now()
                WHERE request_id = %s
                """,
                (
                    requester_id,
                    request.notes,
                    request_id,
                ),
            )

        await connection.commit()

    return {
        "request_id": request_id,
        "status": "CANCELLED",
    }


# ============================================================
# ITEM-LEVEL APPROVAL
# ============================================================

@router.post("/{request_id}/items/{request_item_id}/decide")
async def decide_request_item(
    request_id: str,
    request_item_id: str,
    request: AssetItemDecision,
    current_user=Depends(get_current_user),
):
    decision_maker_id = current_user["person_id"]
    decision_maker_id_str = str(decision_maker_id)
    decision_maker_role = current_user["system_role"]

    if decision_maker_role not in {
        "MANAGER",
        "ADMIN",
        "DEVELOPER",
    }:
        raise HTTPException(
            status_code=403,
            detail=(
                "Only managers, admins, or developers "
                "can decide request items"
            ),
        )

    if request.decision not in {"APPROVED", "REJECTED"}:
        raise HTTPException(
            status_code=400,
            detail="Decision must be APPROVED or REJECTED",
        )

    async with get_connection() as connection:
        async with connection.cursor() as cursor:

            await cursor.execute(
                """
                SELECT
                    requested_by,
                    status
                FROM requests
                WHERE request_id = %s
                FOR UPDATE
                """,
                (request_id,),
            )

            existing_request = await cursor.fetchone()

            if not existing_request:
                raise HTTPException(
                    status_code=404,
                    detail="Request not found",
                )

            requested_by = str(existing_request[0])
            current_status = existing_request[1]

            if requested_by == decision_maker_id_str:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Users cannot approve or reject "
                        "their own requests"
                    ),
                )

            if current_status != "PENDING":
                raise HTTPException(
                    status_code=400,
                    detail="Only PENDING requests can be decided",
                )

            await cursor.execute(
                """
                SELECT
                    ri.request_item_id,
                    ri.asset_id,
                    ri.approval_status,
                    a.status,
                    a.responsible_person_id
                FROM request_items ri
                JOIN assets a
                    ON a.asset_id = ri.asset_id
                WHERE ri.request_item_id = %s
                  AND ri.request_id = %s
                FOR UPDATE OF ri, a
                """,
                (
                    request_item_id,
                    request_id,
                ),
            )

            item = await cursor.fetchone()

            if not item:
                raise HTTPException(
                    status_code=404,
                    detail="Request item not found",
                )

            approval_status = item[2]
            asset_status = item[3]
            responsible_person_id = item[4]

            if approval_status != "PENDING":
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "This request item has already been "
                        f"{approval_status.lower()}"
                    ),
                )

            if decision_maker_role == "MANAGER":
                if (
                    responsible_person_id is None
                    or str(responsible_person_id)
                    != decision_maker_id_str
                ):
                    raise HTTPException(
                        status_code=403,
                        detail=(
                            "Managers can only decide request items "
                            "for their own responsible assets"
                        ),
                    )

            if (
                request.decision == "APPROVED"
                and asset_status != "AVAILABLE"
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Asset is no longer available",
                )

            result = await _apply_item_decision(
                cursor=cursor,
                request_id=request_id,
                items=[(item[0], item[1])],
                decision=request.decision,
                decision_maker_id=decision_maker_id,
                notes=request.notes,
            )

        await connection.commit()

    return {
        "request_id": request_id,
        "request_item_id": request_item_id,
        "asset_id": item[1],
        "approval_status": request.decision,
        "items_decided": result["items_decided"],
        "conflicting_items_rejected": (
            result["conflicting_items_rejected"]
        ),
        "request_status": result["request_status"],
    }


# ============================================================
# DECLARE CHECKOUT
# ============================================================

@router.post("/{request_id}/checkout")
async def declare_checkout(
    request_id: str,
    request: AssetCheckoutDeclare,
    current_user=Depends(get_current_user),
):
    return await _record_pickup(request_id, request, current_user)


@router.post("/{request_id}/checkout/finish")
async def finish_pickup(
    request_id: str,
    request: AssetPickupFinish,
    current_user=Depends(get_current_user),
):
    return await _record_pickup(request_id, request, current_user, pickup_scope=request.pickup_scope)


async def _record_pickup(request_id, request, current_user, *, pickup_scope=None):
    requester_id = current_user["person_id"]

    if not request.asset_ids and pickup_scope is None:
        raise HTTPException(
            status_code=400,
            detail="At least one asset must be declared as taken",
        )

    if len(request.asset_ids) != len(set(request.asset_ids)):
        raise HTTPException(
            status_code=400,
            detail="The same asset cannot be declared more than once",
        )

    async with get_connection() as connection:
        async with connection.cursor() as cursor:

            await cursor.execute(
                """
                SELECT
                    requested_by,
                    status
                FROM requests
                WHERE request_id = %s
                FOR UPDATE
                """,
                (request_id,),
            )

            existing_request = await cursor.fetchone()

            if not existing_request:
                raise HTTPException(
                    status_code=404,
                    detail="Request not found",
                )

            requested_by = str(existing_request[0])
            current_status = existing_request[1]

            if requested_by != str(requester_id):
                raise HTTPException(
                    status_code=403,
                    detail="Only the requester can declare asset checkout",
                )

            if current_status not in {"APPROVED", "CHECKED_OUT", "RETURN_PENDING"}:
                raise HTTPException(
                    status_code=400,
                    detail="Only approved requests can enter checkout",
                )

            not_taken_ids = []
            if pickup_scope is not None:
                await cursor.execute(
                    """
                    SELECT asset_id FROM request_items
                    WHERE request_id = %s
                      AND approval_status = 'APPROVED'
                      AND item_status = 'REQUESTED'
                    """,
                    (request_id,),
                )
                current_scope = {row[0] for row in await cursor.fetchall()}
                if len(pickup_scope) != len(current_scope) or set(pickup_scope) != current_scope:
                    raise HTTPException(409, "Pickup items changed. Refresh and try again.")
                if not set(request.asset_ids).issubset(current_scope):
                    raise HTTPException(400, "Selected items are outside the pickup list.")
                selected = set(request.asset_ids)
                not_taken_ids = [asset_id for asset_id in pickup_scope if asset_id not in selected]

            await cursor.execute(
                """
                SELECT
                    ri.asset_id,
                    ri.approval_status,
                    ri.item_status,
                    a.status,
                    a.current_possession_id,
                    a.responsible_person_id
                FROM request_items ri
                JOIN assets a
                    ON a.asset_id = ri.asset_id
                WHERE ri.request_id = %s
                  AND ri.asset_id = ANY(%s::uuid[])
                ORDER BY ri.asset_id
                FOR UPDATE OF ri, a
                """,
                (request_id, request.asset_ids),
            )
            items_by_asset = {row[0]: row[1:] for row in await cursor.fetchall()}
            for asset_id in request.asset_ids:
                item = items_by_asset.get(asset_id)

                if not item:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Asset {asset_id} does not "
                            "belong to this request"
                        ),
                    )

                approval_status = item[0]
                item_status = item[1]
                asset_status = item[2]

                if approval_status != "APPROVED":
                    raise HTTPException(
                        status_code=400,
                        detail=f"Asset {asset_id} has not been approved",
                    )

                if item_status != "REQUESTED":
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Asset {asset_id} is not currently "
                            "eligible for checkout"
                        ),
                    )

                if asset_status != "AVAILABLE":
                    raise HTTPException(
                        status_code=400,
                        detail=f"Asset {asset_id} is no longer available",
                    )

            await perform_asset_handovers(cursor, [
                dict(
                    asset_id=asset_id,
                    to_possession_id=requested_by,
                    to_status="CHECKED_OUT",
                    performed_by=requested_by,
                    performed_role="USER",
                    reason="Request checkout",
                    allow_user_checkout=True,
                )
                for asset_id in request.asset_ids
            ], locked_assets={
                str(asset_id): (row[3], row[2], row[4])
                for asset_id, row in items_by_asset.items()
            })
            if request.asset_ids:
                await cursor.execute(
                    """
                    UPDATE request_items
                    SET item_status = 'TAKEN', taken_at = now()
                    WHERE request_id = %s AND asset_id = ANY(%s::uuid[])
                      AND item_status = 'REQUESTED' AND approval_status = 'APPROVED'
                    """,
                    (request_id, request.asset_ids),
                )

            if not_taken_ids:
                await cursor.execute(
                    """
                    UPDATE request_items
                    SET item_status = 'NOT_TAKEN', pickup_declined_at = now()
                    WHERE request_id = %s AND asset_id = ANY(%s::uuid[])
                    """,
                    (request_id, not_taken_ids),
                )

            await cursor.execute(
                """
                SELECT COUNT(*) FILTER (
                    WHERE item_status = 'TAKEN'
                )
                FROM request_items
                WHERE request_id = %s
                """,
                (request_id,),
            )

            taken_count = (await cursor.fetchone())[0]

            new_status = current_status
            if current_status != "RETURN_PENDING":
                if taken_count:
                    new_status = "CHECKED_OUT"
                elif pickup_scope is not None:
                    new_status = "COMPLETED"

            await cursor.execute(
                """
                UPDATE requests
                SET
                    status = %s,
                    updated_at = now()
                WHERE request_id = %s
                """,
                (
                    new_status,
                    request_id,
                ),
            )

        await connection.commit()

    return {
        "request_id": request_id,
        "status": new_status,
        "declared_asset_ids": request.asset_ids,
        "not_taken_asset_ids": not_taken_ids,
    }


# ============================================================
# DECLARE RETURN
# ============================================================

@router.post("/{request_id}/return")
async def declare_return(
    request_id: str,
    request: AssetCheckoutDeclare,
    current_user=Depends(get_current_user),
):
    requester_id = current_user["person_id"]

    if not request.asset_ids:
        raise HTTPException(
            status_code=400,
            detail="At least one asset must be declared as returned",
        )

    if len(request.asset_ids) != len(set(request.asset_ids)):
        raise HTTPException(
            status_code=400,
            detail="The same asset cannot be declared more than once",
        )

    async with get_connection() as connection:
        async with connection.cursor() as cursor:

            await cursor.execute(
                """
                SELECT
                    requested_by,
                    status
                FROM requests
                WHERE request_id = %s
                FOR UPDATE
                """,
                (request_id,),
            )

            existing_request = await cursor.fetchone()

            if not existing_request:
                raise HTTPException(
                    status_code=404,
                    detail="Request not found",
                )

            requested_by = str(existing_request[0])
            current_status = existing_request[1]

            if requested_by != str(requester_id):
                raise HTTPException(
                    status_code=403,
                    detail="Only the requester can declare asset return",
                )

            if current_status not in {"CHECKED_OUT", "RETURN_PENDING"}:
                raise HTTPException(
                    status_code=400,
                    detail="Only requests with checked-out equipment can enter return",
                )

            # Validate all assets before changing any of them.
            await cursor.execute(
                """
                SELECT
                    ri.asset_id,
                    ri.item_status,
                    ri.approval_status,
                    a.current_possession_id,
                    a.status
                FROM request_items ri
                JOIN assets a
                    ON a.asset_id = ri.asset_id
                WHERE ri.request_id = %s
                  AND ri.asset_id = ANY(%s::uuid[])
                ORDER BY ri.asset_id
                FOR UPDATE OF ri, a
                """,
                (request_id, request.asset_ids),
            )
            items_by_asset = {row[0]: row[1:] for row in await cursor.fetchall()}
            for asset_id in request.asset_ids:
                item = items_by_asset.get(asset_id)

                if not item:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Asset {asset_id} does not "
                            "belong to this request"
                        ),
                    )

                item_status = item[0]
                approval_status = item[1]
                possession_id = item[2]
                asset_status = item[3]

                if approval_status != "APPROVED":
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Asset {asset_id} was not approved "
                            "for this request"
                        ),
                    )

                if item_status != "TAKEN":
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Asset {asset_id} is not currently "
                            "eligible for return declaration"
                        ),
                    )

                if (
                    str(possession_id) != str(requester_id)
                    or asset_status != "CHECKED_OUT"
                ):
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Asset {asset_id} is not currently "
                            "checked out to the requester"
                        ),
                    )

            placeholders = ", ".join(
                ["%s"] * len(request.asset_ids)
            )

            await cursor.execute(
                f"""
                UPDATE request_items
                SET
                    item_status = 'RETURNED',
                    returned_at = now()
                WHERE request_id = %s
                  AND asset_id IN ({placeholders})
                  AND item_status = 'TAKEN'
                """,
                (
                    request_id,
                    *request.asset_ids,
                ),
            )

            await cursor.execute(
                """
                UPDATE requests
                SET
                    status = 'RETURN_PENDING',
                    updated_at = now()
                WHERE request_id = %s
                """,
                (request_id,),
            )

        await connection.commit()

    return {
        "request_id": request_id,
        "status": "RETURN_PENDING",
        "declared_asset_ids": request.asset_ids,
    }


# ============================================================
# VERIFY RETURN
# ============================================================

@router.post("/{request_id}/return/finish")
@router.post("/{request_id}/return/verify")
async def verify_return(
    request_id: str,
    request: AssetReturnVerify,
    current_user=Depends(get_current_user),
):
    verifier_id = current_user["person_id"]
    verifier_id_str = str(verifier_id)
    verifier_role = current_user["system_role"]

    if verifier_role not in {
        "MANAGER",
        "ADMIN",
        "DEVELOPER",
    }:
        raise HTTPException(
            status_code=403,
            detail=(
                "Only managers, admins, or developers "
                "can verify returns"
            ),
        )

    if request.finish_scope is None and not request.asset_ids:
        raise HTTPException(
            status_code=400,
            detail="Select at least one asset to verify as returned",
        )

    if len(request.asset_ids) != len(set(request.asset_ids)):
        raise HTTPException(
            status_code=400,
            detail="The same asset cannot be verified more than once",
        )

    async with get_connection() as connection:
        async with connection.cursor() as cursor:

            # ------------------------------------------------
            # LOCK REQUEST
            # ------------------------------------------------

            await cursor.execute(
                """
                SELECT
                    requested_by,
                    status
                FROM requests
                WHERE request_id = %s
                FOR UPDATE
                """,
                (request_id,),
            )

            existing_request = await cursor.fetchone()

            if not existing_request:
                raise HTTPException(
                    status_code=404,
                    detail="Request not found",
                )

            requested_by = str(existing_request[0])
            current_status = existing_request[1]

            if requested_by == verifier_id_str:
                raise HTTPException(
                    status_code=403,
                    detail="The requester cannot verify their own return",
                )

            if current_status != "RETURN_PENDING":
                raise HTTPException(
                    status_code=400,
                    detail="Only RETURN_PENDING requests can be verified",
                )

            # ------------------------------------------------
            # GET AND LOCK SELECTED RETURNS
            # ------------------------------------------------

            selected_ids = set(request.asset_ids)
            await cursor.execute(
                """
                SELECT ri.asset_id, ri.item_status, ri.approval_status,
                       a.responsible_person_id, COALESCE(k.is_general, FALSE),
                       a.status, a.current_possession_id
                FROM request_items ri
                JOIN assets a ON a.asset_id = ri.asset_id
                LEFT JOIN kits k ON k.kit_id = a.kit_id
                WHERE ri.request_id = %s
                  AND ri.item_status IN ('RETURNED', 'MISSING')
                  AND ri.approval_status = 'APPROVED'
                  AND (%s OR a.responsible_person_id = %s OR COALESCE(k.is_general, FALSE))
                ORDER BY a.asset_id
                FOR UPDATE OF ri, a
                """,
                (request_id, verifier_role != "MANAGER", verifier_id),
            )
            eligible = await cursor.fetchall()
            eligible_ids = {item[0] for item in eligible}
            if not selected_ids <= eligible_ids:
                raise HTTPException(409, "Return items changed or are outside your review scope. Refresh and retry.")

            missing_items = []
            if request.finish_scope is not None:
                if not eligible_ids or eligible_ids != set(request.finish_scope):
                    raise HTTPException(409, "Return items changed. Refresh and check your selection.")
                missing_items = [
                    item for item in eligible if item[0] not in selected_ids and item[1] == "RETURNED"
                ]
                if not selected_ids and not missing_items:
                    raise HTTPException(400, "Select a recovered asset to verify.")

            items = [item for item in eligible if item[0] in selected_ids]
            for item in items + missing_items:
                expected_status = "MISSING" if item[1] == "MISSING" else "CHECKED_OUT"
                if item[5] != expected_status or str(item[6]) != requested_by:
                    raise HTTPException(409, "Asset custody changed. Reconcile the asset record before verifying.")

            if missing_items:
                missing_ids = [item[0] for item in missing_items]
                await cursor.execute(
                    "UPDATE assets SET status = 'MISSING', updated_at = now() WHERE asset_id = ANY(%s::uuid[])",
                    (missing_ids,),
                )
                await cursor.execute(
                    """
                    INSERT INTO asset_movements
                        (asset_id, movement_type, from_possession_id, to_possession_id,
                         from_status, to_status, reason, performed_by, notes)
                    SELECT asset_id, 'STATUS_CHANGE', current_possession_id, current_possession_id,
                           'CHECKED_OUT', 'MISSING', %s, %s, %s
                    FROM assets WHERE asset_id = ANY(%s::uuid[])
                    """,
                    ("Not received during request return verification", verifier_id, request.notes, missing_ids),
                )
                await cursor.execute(
                    "UPDATE request_items SET item_status = 'MISSING' WHERE request_id = %s AND asset_id = ANY(%s::uuid[])",
                    (request_id, missing_ids),
                )

            # ------------------------------------------------
            # PROCESS SELECTED RETURNS
            # ------------------------------------------------

            handovers = []
            for item in items:
                asset_id = item[0]
                responsible_person_id = item[3]
                is_general_kit = item[4]

                if is_general_kit:
                    return_to_person_id = verifier_id
                else:
                    if responsible_person_id is None:
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"Asset {asset_id} has no "
                                "responsible person for return"
                            ),
                        )

                    return_to_person_id = responsible_person_id

                handovers.append(dict(
                    asset_id=asset_id,
                    to_possession_id=return_to_person_id,
                    to_status="AVAILABLE",
                    performed_by=verifier_id,
                    performed_role=verifier_role,
                    reason="Recovered missing asset" if item[1] == "MISSING" else "Request return",
                    allow_request_return=True,
                    is_general_kit_return=is_general_kit,
                    notes=request.notes,
                ))

            await perform_asset_handovers(cursor, handovers, locked_assets={
                str(item[0]): (item[6], item[5], item[3]) for item in items
            })
            if items:
                await cursor.execute(
                    """
                    UPDATE request_items
                    SET item_status = 'VERIFIED', return_verified_by = %s, return_verified_at = now()
                    WHERE request_id = %s AND asset_id = ANY(%s::uuid[])
                      AND item_status IN ('RETURNED', 'MISSING')
                    """,
                    (verifier_id, request_id, [item[0] for item in items]),
                )

            # ------------------------------------------------
            # DETERMINE REQUEST STATUS
            # ------------------------------------------------

            await cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (
                        WHERE approval_status = 'APPROVED'
                          AND item_status = 'REQUESTED'
                    ),
                    COUNT(*) FILTER (
                        WHERE item_status = 'TAKEN'
                    ),
                    COUNT(*) FILTER (
                        WHERE item_status IN ('RETURNED', 'MISSING')
                    )
                FROM request_items
                WHERE request_id = %s
                """,
                (request_id,),
            )

            (
                approved_remaining,
                taken_remaining,
                returned_remaining,
            ) = await cursor.fetchone()

            if returned_remaining:
                new_status = "RETURN_PENDING"
            elif taken_remaining:
                new_status = "CHECKED_OUT"
            elif approved_remaining:
                new_status = "APPROVED"
            else:
                new_status = "COMPLETED"

            await cursor.execute(
                """
                UPDATE requests
                SET
                    status = %s,
                    updated_at = now()
                WHERE request_id = %s
                """,
                (
                    new_status,
                    request_id,
                ),
            )

        await connection.commit()

    return {
        "request_id": request_id,
        "status": new_status,
        "verified_asset_ids": request.asset_ids,
        "missing_asset_ids": [item[0] for item in missing_items],
    }


# ============================================================
# BULK ITEM-LEVEL APPROVAL
# ============================================================

@router.post("/{request_id}/items/finish")
@router.post("/{request_id}/items/decide-all")
async def decide_all_request_items(
    request_id: str,
    request: AssetBulkDecision,
    current_user=Depends(get_current_user),
):
    decision_maker_id = current_user["person_id"]
    decision_maker_id_str = str(decision_maker_id)
    decision_maker_role = current_user["system_role"]

    if decision_maker_role not in {
        "MANAGER",
        "ADMIN",
        "DEVELOPER",
    }:
        raise HTTPException(
            status_code=403,
            detail=(
                "Only managers, admins, or developers "
                "can decide request items"
            ),
        )

    if request.decision not in {"APPROVED", "REJECTED"}:
        raise HTTPException(
            status_code=400,
            detail="Decision must be APPROVED or REJECTED",
        )

    if request.finish_scope is None and not request.request_item_id:
        raise HTTPException(
            status_code=400,
            detail="Select at least one request item",
        )

    if len(request.request_item_id) != len(set(request.request_item_id)):
        raise HTTPException(
            status_code=400,
            detail="The same request item cannot be selected more than once",
        )

    async with get_connection() as connection:
        async with connection.cursor() as cursor:

            # ------------------------------------------------
            # LOCK REQUEST
            # ------------------------------------------------

            await cursor.execute(
                """
                SELECT
                    requested_by,
                    status
                FROM requests
                WHERE request_id = %s
                FOR UPDATE
                """,
                (request_id,),
            )

            existing_request = await cursor.fetchone()

            if not existing_request:
                raise HTTPException(
                    status_code=404,
                    detail="Request not found",
                )

            requested_by = str(existing_request[0])
            current_status = existing_request[1]

            if requested_by == decision_maker_id_str:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Users cannot approve or reject "
                        "their own requests"
                    ),
                )

            if current_status != "PENDING":
                raise HTTPException(
                    status_code=400,
                    detail="Only PENDING requests can be decided",
                )

            # ------------------------------------------------
            # FETCH AND LOCK SELECTED ITEMS
            # ------------------------------------------------

            selected_ids = set(request.request_item_id)
            if request.finish_scope is not None:
                await cursor.execute(
                    """
                    SELECT ri.request_item_id, ri.asset_id, ri.approval_status, a.status
                    FROM request_items ri
                    JOIN assets a ON a.asset_id = ri.asset_id
                    WHERE ri.request_id = %s AND ri.approval_status = 'PENDING'
                      AND (%s OR a.responsible_person_id = %s)
                    ORDER BY a.asset_id
                    FOR UPDATE OF ri, a
                    """,
                    (request_id, decision_maker_role != "MANAGER", decision_maker_id),
                )
                eligible = await cursor.fetchall()
                eligible_ids = {str(row[0]) for row in eligible}
                if (
                    not eligible_ids
                    or eligible_ids != {str(item_id) for item_id in request.finish_scope}
                    or not selected_ids <= eligible_ids
                    or request.decision != "APPROVED"
                ):
                    raise HTTPException(409, "Review items changed. Refresh and check your selection.")
                rows = [row for row in eligible if str(row[0]) in selected_ids]
                rejected_items = [(row[0], row[1]) for row in eligible if str(row[0]) not in selected_ids]
            else:
                await cursor.execute(
                    """
                    SELECT ri.request_item_id, ri.asset_id, ri.approval_status, a.status
                    FROM request_items ri
                    JOIN assets a ON a.asset_id = ri.asset_id
                    WHERE ri.request_id = %s AND ri.request_item_id = ANY(%s::uuid[])
                      AND (%s OR a.responsible_person_id = %s)
                    ORDER BY a.asset_id
                    FOR UPDATE OF ri, a
                    """,
                    (request_id, request.request_item_id, decision_maker_role != "MANAGER", decision_maker_id),
                )
                rows = await cursor.fetchall()
                if len(rows) != len(selected_ids):
                    raise HTTPException(403, "One or more items are outside your review scope.")
                rejected_items = []

            # ------------------------------------------------
            # VALIDATE ALL SELECTED ITEMS BEFORE CHANGING THEM
            # ------------------------------------------------

            for item in rows:
                request_item_id = item[0]
                approval_status = item[2]
                asset_status = item[3]

                if approval_status != "PENDING":
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Request item {request_item_id} has "
                            f"already been {approval_status.lower()}"
                        ),
                    )

                if (
                    request.decision == "APPROVED"
                    and asset_status != "AVAILABLE"
                ):
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            "One or more selected assets "
                            "are no longer available"
                        ),
                    )

            # ------------------------------------------------
            # APPLY DECISION AND RESOLVE CONFLICTS
            # ------------------------------------------------

            result = None
            if rejected_items:
                result = await _apply_item_decision(
                    cursor, request_id, rejected_items, "REJECTED", decision_maker_id, request.notes,
                    recalculate=not rows,
                )
            if rows:
                result = await _apply_item_decision(
                    cursor, request_id, [(row[0], row[1]) for row in rows],
                    request.decision, decision_maker_id, request.notes,
                )

        await connection.commit()

    return {
        "request_id": request_id,
        "decision": request.decision,
        "items_decided": len(rows) + len(rejected_items),
        "items_approved": len(rows) if request.decision == "APPROVED" else 0,
        "items_rejected": len(rejected_items) + (len(rows) if request.decision == "REJECTED" else 0),
        "conflicting_items_rejected": (
            result["conflicting_items_rejected"]
        ),
        "request_status": result["request_status"],
    }
