from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin,
    admin_portal,
    auth,
    batch_traffic_flow,
    browser_session,
    data_quality,
    dataset_access,
    dataset_batches,
    dataset_mapping,
    datasets,
    direct_upload,
    ds_temporal_aggregation,
    eda,
    experiment_statistics,
    traffic_flow_preview,
)

api_router = APIRouter()
api_router.include_router(eda.router, prefix="/eda", tags=["EDA"])
api_router.include_router(data_quality.router, prefix="/datasets", tags=["Data Quality Audit"])
api_router.include_router(experiment_statistics.router, prefix="/admin/experiment-statistics", tags=["Administration"])
api_router.include_router(batch_traffic_flow.router, prefix="/ds/traffic-flow", tags=["Batch Traffic Flow"])
api_router.include_router(traffic_flow_preview.router, prefix="/local/traffic-flow", tags=["Local Preview"])
api_router.include_router(browser_session.router, prefix="/auth/session", tags=["Browser Session"])
api_router.include_router(dataset_batches.router, prefix='/datasets', tags=['Dataset Batch Management'])
api_router.include_router(direct_upload.router, prefix='/datasets/direct-upload', tags=['Direct S3 Upload'])
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(admin.router, prefix="/admin", tags=["Administration"])
api_router.include_router(admin_portal.router, prefix="/admin/portal", tags=["Administration"])
api_router.include_router(
    dataset_access.admin_router,
    prefix="/admin/datasets",
    tags=["Quản lý quyền truy cập Dataset"],
)
api_router.include_router(
    dataset_access.router, prefix="/datasets", tags=["Quản lý quyền truy cập Dataset"]
)
api_router.include_router(datasets.router, prefix="/datasets", tags=["Data Engineer"])
api_router.include_router(
    datasets.upload_router,
    prefix="/datasets",
    tags=["pNEUMA Dataset Upload Bước 1"],
)
api_router.include_router(
    datasets.review_router,
    prefix="/datasets",
    tags=["Dataset Preview & Review Bước 2"],
)
api_router.include_router(
    dataset_mapping.router,
    prefix="/datasets",
    tags=["Dataset Column Mapping Bước 3"],
)
api_router.include_router(
    datasets.normalization_router,
    prefix="/datasets",
    tags=["Bước 4: Chuẩn hóa Dataset"],
)
api_router.include_router(
    datasets.file_router,
    prefix="/datasets",
    tags=["Bước 5: dữ liệu & phê duyệt Dataset"],
)
api_router.include_router(
    dataset_access.approved_router,
    prefix="/datasets",
    tags=["Data Scientist Dataset Access"],
)
api_router.include_router(
    ds_temporal_aggregation.router,
    prefix="/ds/aggregations",
    tags=["Data Scientist Temporal Aggregation"],
)
