from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError

from app.api.v1.endpoints.mayfly_normalization import NormalizationRoute, access
from app.schemas.mayfly_experiment import RunCommand, Stage
from app.services import mayfly_experiment as service
from app.services import mayfly_forest as forest

router = APIRouter(
    prefix="/ds/mayfly/{group_id}/evaluation-workflow", route_class=NormalizationRoute
)


@router.get("/completed-evaluations")
def completed_evaluations(base: Path = Depends(access)) -> list[dict]:
    return service.completed_evaluations(base)


@router.get("/inputs/{anchor}")
def inputs(anchor: UUID, base: Path = Depends(access)) -> dict:
    context = service.context_for(base, anchor)
    forests = [
        run
        for run in forest.history(base)
        if run["confirmed"]
        and run["data_version"] == context["data_version"]
        and run["normalization_id"] == context["normalization_id"]
    ]
    return {"context": context, "forests": forests, "history": service.history(base, anchor)}


@router.get("/configs/{anchor}/{stage}")
def load_config(anchor: UUID, stage: Stage, base: Path = Depends(access)) -> dict | None:
    return service.read_config(base, stage, anchor)


@router.post("/configs/{stage}")
def save_config(stage: Stage, config: dict, base: Path = Depends(access)) -> dict:
    try:
        settings, _, _, _ = service.validate(base, stage, config)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_context=False, include_input=False)) from exc
    return service.save_config(base, stage, settings)


@router.post("/validate/{stage}")
def validate(stage: Stage, config: dict, base: Path = Depends(access)) -> dict:
    try:
        _, _, _, checks = service.validate(base, stage, config, detailed=True)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_context=False, include_input=False)) from exc
    return {"valid": True, **checks}


@router.post("/runs/{stage}", status_code=202)
def start(
    stage: Stage, command: RunCommand, tasks: BackgroundTasks, base: Path = Depends(access)
) -> dict:
    try:
        prepared = service.prepare(base, stage, command.config)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_context=False, include_input=False)) from exc
    tasks.add_task(service.execute, *prepared)
    return prepared[2]


@router.get("/runs/{run_id}")
def result(run_id: UUID, base: Path = Depends(access)) -> dict:
    return service.status(service.directory(base, run_id))


@router.post("/runs/{run_id}/{action}")
def update(
    run_id: UUID, action: Literal["stop", "save", "confirm"], base: Path = Depends(access)
) -> dict:
    return service.update(service.directory(base, run_id), action)


@router.get("/runs/{run_id}/preview")
def preview(
    run_id: UUID,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    start: str | None = None,
    end: str | None = None,
    models: list[str] = Query(default=[]),
    chart_model: str | None = None,
    base: Path = Depends(access),
) -> dict:
    return service.preview(
        base, service.directory(base, run_id), offset, limit, start, end, models, chart_model
    )


@router.get("/runs/{run_id}/csv")
def export(run_id: UUID, base: Path = Depends(access)) -> Response:
    folder = service.directory(base, run_id)
    record = service.status(folder)
    if not record["saved"]:
        raise HTTPException(409, "Hãy lưu kết quả trước khi xuất.")
    filename = f"mayfly-{record['stage']}-{run_id}.csv"
    if record["stage"] == "evaluation":
        return FileResponse(folder / "metrics.csv", filename=filename, media_type="text/csv")
    frame = service.result_frame(base, folder)
    return Response(
        frame.to_csv(index=False),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
