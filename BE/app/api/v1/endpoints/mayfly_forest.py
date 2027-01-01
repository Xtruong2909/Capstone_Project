from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse

from app.api.v1.endpoints.mayfly_normalization import NormalizationRoute, access
from app.schemas.mayfly_forest import ForestConfig, ForestStart, Resolution
from app.services import mayfly_forest as service

router = APIRouter(prefix="/ds/mayfly/{group_id}/forest", route_class=NormalizationRoute)


@router.get("/datasets")
def datasets(base: Path = Depends(access)) -> list[dict]:
    return service.datasets(base)


@router.get("/config/{normalization_id}")
def configuration(normalization_id: UUID, base: Path = Depends(access)) -> dict | None:
    return service.load_config(base, normalization_id)


@router.post("/config")
def save_config(config: ForestConfig, base: Path = Depends(access)) -> dict:
    return service.save_config(base, config)


@router.post("/validate")
def validate(config: ForestConfig, base: Path = Depends(access)) -> dict:
    service.validate(base, config)
    return {"valid": True}


@router.get("/experiments")
def history(base: Path = Depends(access)) -> list[dict]:
    return service.history(base)


@router.post("/experiments", status_code=202)
def train(config: ForestStart, tasks: BackgroundTasks, base: Path = Depends(access)) -> dict:
    folder, source, report, event = service.prepare(base, config)
    tasks.add_task(service.train, folder, source, report, event)
    return report


@router.get("/experiments/{experiment_id}")
def experiment(experiment_id: UUID, base: Path = Depends(access)) -> dict:
    return service.get_experiment(service.experiment_dir(base, experiment_id))


@router.post("/experiments/{experiment_id}/stop")
def stop(experiment_id: UUID, base: Path = Depends(access)) -> dict:
    return service.stop(service.experiment_dir(base, experiment_id))


@router.post("/experiments/{experiment_id}/{key}/save")
def save(experiment_id: UUID, key: Resolution, base: Path = Depends(access)) -> dict:
    return service.save_model(service.experiment_dir(base, experiment_id), key)


@router.get("/experiments/{experiment_id}/{key}/download")
def download(experiment_id: UUID, key: Resolution, base: Path = Depends(access)) -> FileResponse:
    folder = service.experiment_dir(base, experiment_id)
    model = service.get_experiment(folder)["models"].get(key)
    if not model or not model["saved"]:
        raise HTTPException(409, "Cần lưu mô hình trước khi tải.")
    return FileResponse(
        folder / f"{key}.joblib", filename=f"{model['name']}_{experiment_id}.joblib"
    )


@router.post("/experiments/{experiment_id}/confirm")
def confirm(experiment_id: UUID, base: Path = Depends(access)) -> dict:
    return service.confirm(service.experiment_dir(base, experiment_id))
