
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from uuid import UUID

from app.database import get_connection
from app.schemas.asset import (
    AssetHandoverRequest,
    AssetMovementResponse,
    AssetResponse,
    AssetStatusChangeRequest,
    DirectCheckoutRequest,
)
from app.services.asset_handover import perform_asset_handover
from app.auth import get_current_user, require_role


router = APIRouter(
    prefix="/api/assets",
    tags=["Assets"],
)


ASSET_SELECT = """
SELECT
    a.asset_id,
    a.asset_code,
    a.name,
    a.make,
    a.model,
    a.asset_type,
    a.serial_number,
    a.team_id,
    t.team_code,
    t.team_name,
    a.kit_id,
    k.kit_code,
    k.kit_name,
    a.responsible_person_id,
    CONCAT(rp.first_name, ' ', rp.last_name),
    a.current_possession_id,
    CONCAT(cp.first_name, ' ', cp.last_name),
    a.status,
    a.notes,
    a.updated_at
FROM assets a
JOIN teams t
    ON t.team_id = a.team_id
JOIN kits k
    ON k.kit_id = a.kit_id
LEFT JOIN people rp
    ON rp.person_id = a.responsible_person_id
LEFT JOIN people cp
    ON cp.person_id = a.current_possession_id
"""


def _asset_response(row):
    return AssetResponse(
        asset_id=row[0],
        asset_code=row[1],
        name=row[2],
        make=row[3],
        model=row[4],
        asset_type=row[5],
        serial_number=row[6],
        team_id=row[7],
        team_code=row[8],
        team_name=row[9],
        kit_id=row[10],
        kit_code=row[11],
        kit_name=row[12],
        responsible_person_id=row[13],
        responsible_person_name=row[14],
        current_possession_id=row[15],
        current_possession_name=row[16],
        status=row[17],
        notes=row[18],
        updated_at=row[19],
    )


@router.get("", response_model=list[AssetResponse])
def get_assets(current_user=Depends(get_current_user)):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(ASSET_SELECT + " ORDER BY a.asset_code")
            rows = cursor.fetchall()
    return [_asset_response(row) for row in rows]


@router.get("/{asset_id}", response_model=AssetResponse)
def get_asset(asset_id: UUID, current_user=Depends(get_current_user)):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(ASSET_SELECT + " WHERE a.asset_id = %s", (asset_id,))
            row = cursor.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    return _asset_response(row)


@router.get(
    "/{asset_id}/movements",
    response_model=list[AssetMovementResponse],
)
def get_asset_movements(
    asset_id: str,
    current_user=Depends(get_current_user),
):
    return _read_asset_movements(asset_id)


@router.get("/{asset_id}/movements/page")
def get_asset_movement_page(
    asset_id: UUID,
    limit: int = Query(25, ge=1, le=100),
    before_created_at: datetime | None = None,
    before_id: UUID | None = None,
    current_user=Depends(get_current_user),
):
    if (before_created_at is None) != (before_id is None):
        raise HTTPException(422, "Both cursor fields are required")
    movements = _read_asset_movements(asset_id, limit + 1, before_created_at, before_id)
    visible = movements[:limit]
    next_cursor = None
    if len(movements) > limit:
        last = visible[-1]
        next_cursor = {"before_created_at": last.created_at, "before_id": last.movement_id}
    return {"items": visible, "next_cursor": next_cursor}


def _read_asset_movements(asset_id, limit=None, before_created_at=None, before_id=None):
    params = [asset_id]
    where = ""
    if before_id is not None:
        where = " AND (created_at, movement_id) < (%s, %s)"
        params.extend([before_created_at, before_id])
    order = " ORDER BY created_at DESC"
    if limit is not None:
        order += ", movement_id DESC LIMIT %s"
        params.append(limit)

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM assets
                WHERE asset_id = %s
                """,
                (asset_id,),
            )

            if not cursor.fetchone():
                raise HTTPException(
                    status_code=404,
                    detail="Asset not found",
                )

            cursor.execute(
                """
                SELECT
                    movement_id,
                    asset_id,
                    movement_type,
                    from_kit_id,
                    to_kit_id,
                    from_responsible_person_id,
                    to_responsible_person_id,
                    from_possession_id,
                    to_possession_id,
                    from_status,
                    to_status,
                    reason,
                    performed_by,
                    notes,
                    created_at
                FROM asset_movements
                WHERE asset_id = %s
                """ + where + order,
                tuple(params),
            )
            rows = cursor.fetchall()

    return [
        AssetMovementResponse(
            movement_id=row[0],
            asset_id=row[1],
            movement_type=row[2],
            from_kit_id=row[3],
            to_kit_id=row[4],
            from_responsible_person_id=row[5],
            to_responsible_person_id=row[6],
            from_possession_id=row[7],
            to_possession_id=row[8],
            from_status=row[9],
            to_status=row[10],
            reason=row[11],
            performed_by=row[12],
            notes=row[13],
            created_at=row[14],
        )
        for row in rows
    ]


@router.post("/{asset_id}/handover")
def handover_asset(
    asset_id: str,
    request: AssetHandoverRequest,
    current_user=Depends(get_current_user),
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            result = perform_asset_handover(
                cursor,
                asset_id=asset_id,
                to_possession_id=request.to_possession_id,
                to_status=request.to_status,
                performed_by=current_user["person_id"],
                performed_role=current_user["system_role"],
                reason=request.reason,
                notes=request.notes,
            )

        connection.commit()

    return {
        "movement_id": result["movement_id"],
        "asset_id": asset_id,
        "status": result["to_status"],
    }


@router.post("/{asset_id}/status")
def change_asset_status(
    asset_id: str,
    request: AssetStatusChangeRequest,
    current_user=Depends(get_current_user),
):
    performed_by = current_user["person_id"]
    performed_role = current_user["system_role"]

    if performed_role not in {"MANAGER", "ADMIN", "DEVELOPER"}:
        raise HTTPException(
            status_code=403,
            detail=(
                "Only managers, admins, or developers "
                "can change asset status"
            ),
        )

    valid_statuses = {
        "AVAILABLE",
        "CHECKED_OUT",
        "BORROWED",
        "IN_SERVICE",
        "DAMAGED",
        "MISSING",
        "LOST",
        "RETIRED",
    }

    if request.to_status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid asset status: {request.to_status}",
        )

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    status,
                    responsible_person_id
                FROM assets
                WHERE asset_id = %s
                FOR UPDATE
                """,
                (asset_id,),
            )
            asset = cursor.fetchone()

            if not asset:
                raise HTTPException(
                    status_code=404,
                    detail="Asset not found",
                )

            from_status, responsible_person_id = asset

            if (
                performed_role == "MANAGER"
                and str(responsible_person_id) != performed_by
            ):
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Managers can only change the status "
                        "of their own assets"
                    ),
                )

            if from_status == "MISSING":
                cursor.execute(
                    "SELECT 1 FROM request_items WHERE asset_id = %s AND item_status = 'MISSING' LIMIT 1",
                    (asset_id,),
                )
                if cursor.fetchone():
                    raise HTTPException(409, "Recover this asset through its request return review.")

            if from_status == request.to_status:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Asset is already in status "
                        f"{request.to_status}"
                    ),
                )

            cursor.execute(
                """
                UPDATE assets
                SET
                    status = %s,
                    updated_at = now()
                WHERE asset_id = %s
                """,
                (request.to_status, asset_id),
            )

            cursor.execute(
                """
                INSERT INTO asset_movements (
                    asset_id,
                    movement_type,
                    from_status,
                    to_status,
                    reason,
                    performed_by,
                    notes
                )
                VALUES (
                    %s,
                    'STATUS_CHANGE',
                    %s,
                    %s,
                    %s,
                    %s,
                    %s
                )
                RETURNING movement_id
                """,
                (
                    asset_id,
                    from_status,
                    request.to_status,
                    request.reason,
                    performed_by,
                    request.notes,
                ),
            )
            movement_id = cursor.fetchone()[0]

        connection.commit()

    return {
        "movement_id": movement_id,
        "asset_id": asset_id,
        "status": request.to_status,
    }



@router.post("/direct-checkout")
def direct_checkout(
    request: DirectCheckoutRequest,
    current_user=Depends(
        require_role("MANAGER", "ADMIN", "DEVELOPER")
    ),
):
    person_id = current_user["person_id"]
    role = current_user["system_role"]

    if not request.asset_ids:
        raise HTTPException(
            status_code=400,
            detail="Select at least one asset to check out",
        )

    if len(request.asset_ids) != len(set(request.asset_ids)):
        raise HTTPException(
            status_code=400,
            detail="Duplicate assets are not allowed",
        )

    with get_connection() as connection:
        with connection.cursor() as cursor:

            # 1. Validate every asset before changing anything.
            for asset_id in request.asset_ids:
                cursor.execute(
                    """
                    SELECT
                        a.status,
                        a.responsible_person_id,
                        k.assigned_person_id,
                        k.active
                    FROM assets a
                    JOIN kits k ON k.kit_id = a.kit_id
                    WHERE a.asset_id = %s
                    FOR UPDATE OF a, k
                    """,
                    (asset_id,),
                )

                asset = cursor.fetchone()

                if not asset:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Asset {asset_id} not found",
                    )

                (
                    asset_status,
                    responsible_person_id,
                    assigned_person_id,
                    kit_active,
                ) = asset

                if asset_status != "AVAILABLE":
                    raise HTTPException(
                        status_code=400,
                        detail=f"Asset {asset_id} is not available",
                    )

                if not kit_active:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Asset {asset_id} belongs "
                            "to an inactive kit"
                        ),
                    )

                if role == "MANAGER" and (
                    str(assigned_person_id) != person_id
                    or str(responsible_person_id) != person_id
                ):
                    raise HTTPException(
                        status_code=403,
                        detail=(
                            "Managers can only check out "
                            "assets from their own kit"
                        ),
                    )

            # 2. Directly update each asset and record its status change.
            for asset_id in request.asset_ids:
                cursor.execute(
                    """
                    UPDATE assets
                    SET
                        status = 'CHECKED_OUT',
                        current_possession_id = %s,
                        updated_at = now()
                    WHERE asset_id = %s
                    """,
                    (UUID(person_id), asset_id),
                )

                cursor.execute(
                    """
                    INSERT INTO asset_movements (
                        asset_id,
                        movement_type,
                        from_status,
                        to_status,
                        reason,
                        performed_by,
                        notes
                    )
                    VALUES (
                        %s,
                        'STATUS_CHANGE',
                        'AVAILABLE',
                        'CHECKED_OUT',
                        'Direct checkout',
                        %s,
                        %s
                    )
                    """,
                    (
                        asset_id,
                        person_id,
                        request.notes,
                    ),
                )

        connection.commit()

    return {
        "message": (
            f"{len(request.asset_ids)} asset(s) "
            "checked out successfully."
        ),
        "checked_out_asset_ids": request.asset_ids,
    }

    
@router.post("/direct-return")
def direct_return(
    request: DirectCheckoutRequest,
    current_user=Depends(
        require_role("MANAGER", "ADMIN", "DEVELOPER")
    ),
):
    person_id = current_user["person_id"]
    role = current_user["system_role"]

    if not request.asset_ids:
        raise HTTPException(
            status_code=400,
            detail="Select at least one asset to return",
        )

    if len(request.asset_ids) != len(set(request.asset_ids)):
        raise HTTPException(
            status_code=400,
            detail="Duplicate assets are not allowed",
        )

    with get_connection() as connection:
        with connection.cursor() as cursor:
            # Validate every asset before making any changes.
            for asset_id in request.asset_ids:
                cursor.execute(
                    """
                    SELECT
                        a.status,
                        a.responsible_person_id,
                        k.assigned_person_id
                    FROM assets a
                    JOIN kits k ON k.kit_id = a.kit_id
                    WHERE a.asset_id = %s
                    FOR UPDATE OF a, k
                    """,
                    (asset_id,),
                )
                asset = cursor.fetchone()

                if not asset:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Asset {asset_id} not found",
                    )

                status, responsible_person_id, assigned_person_id = asset

                cursor.execute(
                    """
                    SELECT 1 FROM request_items ri
                    JOIN requests r ON r.request_id = ri.request_id
                    WHERE ri.asset_id = %s AND ri.item_status IN ('TAKEN', 'RETURNED')
                      AND r.status IN ('CHECKED_OUT', 'RETURN_PENDING')
                    LIMIT 1
                    """,
                    (asset_id,),
                )
                if cursor.fetchone():
                    raise HTTPException(409, "Return this asset through its equipment request.")

                if status != "CHECKED_OUT":
                    raise HTTPException(
                        status_code=400,
                        detail=f"Asset {asset_id} is not checked out",
                    )

                if role == "MANAGER" and (
                    str(responsible_person_id) != person_id
                    or str(assigned_person_id) != person_id
                ):
                    raise HTTPException(
                        status_code=403,
                        detail=(
                            "Managers can only return assets "
                            "from their own kit"
                        ),
                    )

            # All assets passed validation. Return them.
            for asset_id in request.asset_ids:
                cursor.execute(
                    """
                    UPDATE assets
                    SET
                        status = 'AVAILABLE',
                        current_possession_id = NULL,
                        updated_at = now()
                    WHERE asset_id = %s
                    """,
                    (asset_id,),
                )

                # STATUS_CHANGE requires from_status and to_status.
                # Possession is cleared on the asset itself above.
                cursor.execute(
                    """
                    INSERT INTO asset_movements (
                        asset_id,
                        movement_type,
                        from_status,
                        to_status,
                        reason,
                        performed_by,
                        notes
                    )
                    VALUES (
                        %s,
                        'STATUS_CHANGE',
                        'CHECKED_OUT',
                        'AVAILABLE',
                        'Direct return',
                        %s,
                        %s
                    )
                    """,
                    (
                        asset_id,
                        person_id,
                        request.notes,
                    ),
                )

        connection.commit()

    return {
        "message": (
            f"{len(request.asset_ids)} asset(s) returned successfully."
        ),
        "returned_asset_ids": request.asset_ids,
    }
