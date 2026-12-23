from uuid import UUID

from fastapi import HTTPException


def _describe_handover(
    *,
    asset,
    active_people,
    asset_id: UUID,
    to_possession_id: UUID,
    to_status: str,
    performed_by: str,
    performed_role: str,
    reason: str | None = None,
    notes: str | None = None,
    allow_user_checkout: bool = False,
    allow_direct_checkout: bool = False,
    allow_request_return: bool = False,
    is_general_kit_return: bool = False,
):
    # Validate the operation's permission mode.
    if allow_user_checkout and allow_direct_checkout:
        raise HTTPException(
            status_code=400,
            detail="Checkout permission modes cannot be combined",
        )

    # Direct checkout is restricted to managers and above.
    if allow_direct_checkout:
        if performed_role not in {"MANAGER", "ADMIN", "DEVELOPER"}:
            raise HTTPException(
                status_code=403,
                detail="You do not have permission for direct checkout",
            )

        if to_status != "CHECKED_OUT":
            raise HTTPException(
                status_code=400,
                detail="Direct checkout must use CHECKED_OUT status",
            )

        if str(to_possession_id) != str(performed_by):
            raise HTTPException(
                status_code=403,
                detail="You can only check out assets to yourself",
            )

    # Users may only perform explicitly permitted request checkouts.
    if performed_role == "USER":
        if not allow_user_checkout or to_status != "CHECKED_OUT":
            raise HTTPException(
                status_code=403,
                detail="You do not have permission to handover assets",
            )

        if str(to_possession_id) != str(performed_by):
            raise HTTPException(
                status_code=403,
                detail="You can only check out assets to yourself",
            )

    elif performed_role not in {"MANAGER", "ADMIN", "DEVELOPER"}:
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to handover assets",
        )

    # Validate the requested destination status.
    if to_status not in {"AVAILABLE", "CHECKED_OUT", "BORROWED"}:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid handover status: {to_status}",
        )

    if not asset:
        raise HTTPException(
            status_code=404,
            detail="Asset not found",
        )

    from_possession_id, from_status, responsible_person_id = asset

    # Managers may only operate on their responsible assets.
    if (
        performed_role == "MANAGER"
        and not (allow_request_return and is_general_kit_return)
        and str(responsible_person_id) != str(performed_by)
    ):
        raise HTTPException(
            status_code=403,
            detail="Managers can only handover their own assets",
        )

    # Checkout is only permitted for available assets.
    if allow_user_checkout or allow_direct_checkout:
        if from_status != "AVAILABLE":
            raise HTTPException(
                status_code=400,
                detail="Only available assets can be checked out",
            )

    # A normal handover requires an existing physical holder.
    if from_possession_id is None:
        if not (allow_user_checkout or allow_direct_checkout):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Asset has no current possession holder. "
                    "Use an assignment operation instead of handover"
                ),
            )

    if str(to_possession_id) not in active_people:
        raise HTTPException(
            status_code=400,
            detail="Receiving person is not active",
        )

    # Prevent meaningless handovers and status transitions.
    if (
        from_possession_id is not None
        and str(from_possession_id) == str(to_possession_id)
        and not allow_direct_checkout
        and not allow_request_return
    ):
        raise HTTPException(
            status_code=400,
            detail="Asset is already in the possession of this person",
        )

    if from_status == to_status:
        raise HTTPException(
            status_code=400,
            detail=f"Asset is already in status {to_status}",
        )

    # An available asset being checked out is an assignment.
    # A transfer from an existing holder is a handover.
    is_checkout_assignment = (
        from_status == "AVAILABLE"
        and to_status == "CHECKED_OUT"
    )

    movement_type = (
        "ASSIGNMENT"
        if is_checkout_assignment
        else "STATUS_CHANGE" if str(from_possession_id) == str(to_possession_id)
        else "HANDOVER"
    )

    return {
        "asset_id": asset_id,
        "movement_type": movement_type,
        "from_possession_id": from_possession_id,
        "to_possession_id": to_possession_id,
        "from_status": from_status,
        "to_status": to_status,
        "reason": reason,
        "performed_by": performed_by,
        "notes": notes,
    }


async def perform_asset_handover(cursor, **handover):
    (result,) = await perform_asset_handovers(cursor, [handover])
    return result


async def perform_asset_handovers(cursor, handovers, *, locked_assets=None):
    if not handovers:
        return []
    if locked_assets is None:
        await cursor.execute(
            """
            SELECT asset_id, current_possession_id, status, responsible_person_id
            FROM assets WHERE asset_id = ANY(%s::uuid[])
            ORDER BY asset_id FOR UPDATE
            """,
            ([handover["asset_id"] for handover in handovers],),
        )
        locked_assets = {str(row[0]): row[1:] for row in await cursor.fetchall()}
    await cursor.execute(
        "SELECT person_id FROM people WHERE active = TRUE AND person_id = ANY(%s::uuid[])",
        (list({handover["to_possession_id"] for handover in handovers}),),
    )
    active_people = {str(row[0]) for row in await cursor.fetchall()}
    movements = [
        _describe_handover(
            **handover, asset=locked_assets.get(str(handover["asset_id"])), active_people=active_people,
        )
        for handover in handovers
    ]
    # Populate the actual table types so status and movement enums retain their
    # database types. Only explicitly listed columns are written.
    await cursor.execute(
        """
        UPDATE assets AS a
        SET current_possession_id = changes.current_possession_id,
            status = changes.status, updated_at = now()
        FROM jsonb_populate_recordset(NULL::assets, %s::jsonb) AS changes
        WHERE a.asset_id = changes.asset_id
        """,
        ([
            {"asset_id": str(row["asset_id"]), "current_possession_id": str(row["to_possession_id"]), "status": row["to_status"]}
            for row in movements
        ],),
    )
    await cursor.execute(
        """
        INSERT INTO asset_movements (
            asset_id, movement_type, from_possession_id, to_possession_id,
            from_status, to_status, reason, performed_by, notes
        )
        SELECT asset_id, movement_type, from_possession_id, to_possession_id,
               from_status, to_status, reason, performed_by, notes
        FROM jsonb_populate_recordset(NULL::asset_movements, %s::jsonb)
        RETURNING asset_id, movement_id
        """,
        ([{key: str(value) if isinstance(value, UUID) else value for key, value in row.items()}
          for row in movements],),
    )
    movement_ids = {str(asset_id): movement_id for asset_id, movement_id in await cursor.fetchall()}
    return [dict(row, movement_id=movement_ids[str(row["asset_id"])]) for row in movements]
