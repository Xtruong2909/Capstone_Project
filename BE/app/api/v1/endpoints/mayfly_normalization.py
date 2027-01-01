import logging
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app.core.deps import get_current_user
from app.database.database import get_db
from app.models.user import User
from app.schemas.mayfly_normalization import NormalizationSettings
from app.services import mayfly_normalization as service


class NormalizationRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await original(request)
            except (ValueError, KeyError, OSError) as exc:
                logging.getLogger(__name__).exception("Mayfly normalization failed")
                detail = (
                    str(exc)
                    if type(exc) is ValueError
                    else "Không đọc/ghi được dữ liệu Mayfly. Kiểm tra bộ Train/Test và thư mục kết quả."
                )
                raise HTTPException(409, detail) from exc

        return handle


router = APIRouter(prefix="/ds/mayfly/{group_id}/normalization", route_class=NormalizationRoute)


def access(
    group_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> Path:
    return service.workspace(db, current_user, group_id)


@router.post("")
def run(settings: NormalizationSettings, base: Path = Depends(access)) -> dict:
    return service.run(base, settings)


@router.post("/{run_id}/save")
def save(run_id: UUID, base: Path = Depends(access)) -> dict:
    return service.save(base, run_id)


@router.get("/{run_id}")
def saved(run_id: UUID, base: Path = Depends(access)) -> dict:
    folder = service.locate(base, run_id)
    if folder.parent.name != "saved":
        raise HTTPException(404, "Kết quả chưa được lưu.")
    return service.report_for(folder)


@router.get("/{run_id}/column")
def column(
    run_id: UUID,
    config: Literal["A1", "A2", "A3"],
    side: Literal["train", "test"],
    index: int = Query(ge=0, lt=200),
    offset: int = Query(0, ge=0),
    base: Path = Depends(access),
) -> dict:
    return service.inspect_column(service.locate(base, run_id), config, side, index, offset)
