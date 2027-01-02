import { Routes, Route, Navigate } from 'react-router-dom'
import MainLayout from './components/MainLayout'
import ProtectedRoute from './components/ProtectedRoute'
import HomePage from './features/home/HomePage'
import LoginPage from './features/auth/LoginPage'
import ForgotPasswordPage from './features/auth/ForgotPasswordPage'
import InitialPasswordPage from './features/auth/InitialPasswordPage'

// Admin features
import AdminLayout from './features/admin/AdminLayout'
import AdminOverview from './features/admin/pages/AdminOverview'
import AdminUsersPage from './features/admin/pages/AdminUsersPage'
import AdminDatasetsPage from './features/admin/pages/AdminDatasetsPage'
import AdminAvailableDatasetsPage from './features/admin/pages/AdminAvailableDatasetsPage'
import AdminAuditLogsPage from './features/admin/pages/AdminAuditLogsPage'
import AdminExperimentStatisticsPage from './features/admin/pages/AdminExperimentStatisticsPage'
import AdminForecastOriginsPage from './features/admin/pages/AdminForecastOriginsPage'

// Data Engineer features
import EngineerLayout from './features/engineer/EngineerLayout'
import { EngineerUploadProvider } from './context/EngineerUploadContext.jsx'
import EngineerOverviewPage from './features/engineer/pages/EngineerOverviewPage'
import EngineerCatalogPage from './features/engineer/pages/EngineerCatalogPage'
import EngineerUploadPage from './features/engineer/pages/EngineerUploadPage'
import EngineerPreviewPage from './features/engineer/pages/EngineerPreviewPage'
import EngineerPipelineStudioPage from './features/engineer/pages/EngineerPipelineStudioPage'
import EngineerSubmissionsPage from './features/engineer/pages/EngineerSubmissionsPage'

// Data Scientist features
import ScientistLayout from './features/scientist/ScientistLayout'
import ScientistOverviewPage from './features/scientist/pages/ScientistOverviewPage'
import ScientistApprovedDatasetsPage from './features/scientist/pages/ScientistApprovedDatasetsPage'
import ScientistEdaPage from './features/scientist/pages/ScientistEdaPage'
import ScientistFeatureSplitPage from './features/scientist/pages/ScientistFeatureSplitPage'
import ScientistEdaTrainTestPage from './features/scientist/pages/ScientistEdaTrainTestPage'
import ScientistDatasetSessionsPage from './features/scientist/pages/ScientistDatasetSessionsPage'
import ScientistDatasetPreviewPage from './features/scientist/pages/ScientistDatasetPreviewPage'
import ScientistTrainingPage from './features/scientist/pages/ScientistTrainingPage'
import MayflyPreprocessingPage from './features/scientist/pages/MayflyPreprocessingPage'
import MayflyTemporalAggregationPage from './features/scientist/pages/MayflyTemporalAggregationPage'
import MayflySpatiotemporalFeaturesPage from './features/scientist/pages/MayflySpatiotemporalFeaturesPage'
import MayflyTargetConstructionPage from './features/scientist/pages/MayflyTargetConstructionPage'
import MayflyTrainTestPage from './features/scientist/pages/MayflyTrainTestPage'
import MayflyNormalizationPage from './features/scientist/pages/MayflyNormalizationPage'
import MayflyForestPage from './features/scientist/pages/MayflyForestPage'
import MayflyExperimentPage from './features/scientist/pages/MayflyExperimentPage'
import ScientistValidationCandidatePage from './features/scientist/pages/ScientistValidationCandidatePage'
import ScientistAggregationChartsPage from './features/scientist/pages/ScientistAggregationChartsPage'
import ScientistPredictionPage from './features/scientist/pages/ScientistPredictionPage'
import ScientistForecastDetailPage from './features/scientist/pages/ScientistForecastDetailPage'
import ScientistExperimentsPage from './features/scientist/pages/ScientistExperimentsPage'
import ScientistExperimentComparisonPage from './features/scientist/pages/ScientistExperimentComparisonPage'
import ScientistComparisonsPage from './features/scientist/pages/ScientistComparisonsPage'
import ScientistTrafficTemporalPage from './features/scientist/pages/ScientistTrafficTemporalPage'
import ScientistFixedInputStepsPage from './features/scientist/pages/ScientistFixedInputStepsPage'
import ScientistBestOverallPage from './features/scientist/pages/ScientistBestOverallPage'
import ScientistExperimentSetupPage from './features/scientist/pages/ScientistExperimentSetupPage'
import ScientistSharesPage from './features/scientist/pages/ScientistSharesPage'
import BusinessSharedResultsPage from './features/business/pages/BusinessSharedResultsPage'
import TrafficFlowPreviewPage from './features/scientist/pages/TrafficFlowPreviewPage'

// Other role workspaces

export default function App() {
  return (
    <Routes>
      {import.meta.env.DEV && <Route path="/local/traffic-flow" element={<TrafficFlowPreviewPage />} />}
      {/* Public Pages */}
      <Route element={<MainLayout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/change-password" element={<InitialPasswordPage />} />
      </Route>

      {/* Admin Portal (Protected: only 'admin' role) */}
      <Route element={<ProtectedRoute allowedRoles={['admin']} />}>
        <Route path="/admin" element={<AdminLayout />}>
          <Route index element={<AdminOverview />} />
          <Route path="users" element={<AdminUsersPage />} />
          <Route path="datasets" element={<AdminDatasetsPage />} />
          <Route path="datasets-available" element={<AdminAvailableDatasetsPage />} />
          <Route path="audit-logs" element={<AdminAuditLogsPage />} />
          <Route path="experiment-statistics" element={<AdminExperimentStatisticsPage />} />
          <Route path="forecast-origins" element={<AdminForecastOriginsPage />} />
        </Route>
      </Route>

      {/* Data Engineer Workspace (Protected: only 'data_engineer' role) */}
      <Route element={<ProtectedRoute allowedRoles={['data_engineer']} />}>
        <Route path="/engineer" element={<EngineerUploadProvider><EngineerLayout /></EngineerUploadProvider>}>
          <Route index element={<EngineerOverviewPage />} />
          <Route path="datasets" element={<EngineerCatalogPage />} />
          <Route path="upload" element={<EngineerUploadPage />} />
          <Route path="preview" element={<EngineerPreviewPage />} />
          <Route path="pipeline-studio" element={<EngineerPipelineStudioPage />} />
          <Route path="submissions" element={<EngineerSubmissionsPage />} />
        </Route>
      </Route>

      {/* Data Scientist Workspace */}
      <Route element={<ProtectedRoute allowedRoles={['data_scientist']} />}>
        <Route path="/scientist" element={<ScientistLayout />}>
          <Route index element={<ScientistOverviewPage />} />
          <Route path="datasets" element={<ScientistApprovedDatasetsPage />} />
          <Route path="datasets/groups/:groupId" element={<ScientistApprovedDatasetsPage />} />
          <Route path="datasets/groups/:groupId/train" element={<ScientistTrainingPage />} />
          <Route path="datasets/groups/:groupId/preprocessing" element={<MayflyPreprocessingPage />} />
          <Route path="datasets/groups/:groupId/mayfly-temporal-aggregation" element={<MayflyTemporalAggregationPage />} />
          <Route path="datasets/groups/:groupId/mayfly-spatiotemporal-features" element={<MayflySpatiotemporalFeaturesPage />} />
          <Route path="datasets/groups/:groupId/mayfly-target-construction" element={<MayflyTargetConstructionPage />} />
          <Route path="datasets/groups/:groupId/mayfly-train-test" element={<MayflyTrainTestPage />} />
          <Route path="datasets/groups/:groupId/mayfly-normalization" element={<MayflyNormalizationPage />} />
          <Route path="datasets/groups/:groupId/mayfly-forest" element={<MayflyForestPage />} />
          <Route path="datasets/groups/:groupId/mayfly-evaluation-workflow" element={<MayflyExperimentPage />} />
          <Route path="datasets/groups/:groupId/train/traffic-flow" element={<TrafficFlowPreviewPage />} />
          <Route path="validation-studies/:studyId/candidates/:candidateIndex" element={<ScientistValidationCandidatePage />} />
          <Route path="datasets/groups/:groupId/train/validation" element={<ScientistTrainingPage trainingMode="validation" />} />
          <Route path="datasets/groups/:groupId/train/reference" element={<ScientistTrainingPage trainingMode="reference" />} />
          <Route path="datasets/groups/:groupId/train/aggregation-charts" element={<ScientistAggregationChartsPage />} />
          <Route path="datasets/groups/:groupId/predict" element={<ScientistPredictionPage />}>
            <Route path="forecasts/:forecastId" element={<ScientistForecastDetailPage />} />
          </Route>
          <Route path="forecasts/:forecastId" element={<ScientistForecastDetailPage />} />
          <Route path="experiments" element={<ScientistExperimentsPage />} />
          <Route path="experiments/groups/:groupId" element={<ScientistExperimentsPage />} />
          <Route path="experiments/groups/:groupId/new" element={<ScientistExperimentSetupPage />} />
          <Route path="experiments/groups/:groupId/compare" element={<ScientistExperimentComparisonPage />} />
          <Route path="comparisons" element={<ScientistComparisonsPage />} />
          <Route path="experiments/groups/:groupId/best-overall" element={<ScientistBestOverallPage />} />
          <Route path="experiments/groups/:groupId/:experimentId" element={<ScientistExperimentsPage />} />
          <Route path="experiments/:datasetId" element={<ScientistExperimentsPage />} />
          <Route path="experiments/:datasetId/:experimentId" element={<ScientistExperimentsPage />} />
          <Route path="shares" element={<ScientistSharesPage />} />
          <Route path="preview" element={<Navigate to="/scientist/datasets" replace />} />
          <Route path="datasets/:datasetId/files/:fileId" element={<ScientistDatasetSessionsPage />} />
          <Route path="datasets/:datasetId/files/:fileId/eda" element={<ScientistEdaPage />} />
          <Route path="datasets/:datasetId/files/:fileId/traffic-temporal/:jobId" element={<ScientistTrafficTemporalPage />} />
          <Route path="datasets/:datasetId/files/:fileId/traffic-temporal/:jobId/input-features" element={<ScientistFixedInputStepsPage />} />
          <Route path="datasets/:datasetId/files/:fileId/traffic-temporal/:jobId/input-features/target" element={<ScientistFixedInputStepsPage target />} />
          <Route path="datasets/:datasetId/files/:fileId/feature-splits/:jobId" element={<ScientistFeatureSplitPage />} />
          <Route path="datasets/:datasetId/files/:fileId/feature-splits/:jobId/training" element={<ScientistFeatureSplitPage training />} />
          <Route path="datasets/:datasetId/files/:fileId/feature-splits/:jobId/training/validation" element={<ScientistFeatureSplitPage training validation />} />
          <Route path="datasets/:datasetId/files/:fileId/feature-splits/:jobId/training/train-test/:studyId" element={<ScientistEdaTrainTestPage />} />
          <Route path="datasets/:datasetId/files/:fileId/feature-splits/:jobId/training/train-test/:studyId/setup" element={<ScientistEdaTrainTestPage setup />} />
          <Route path="datasets/groups/:groupId/eda" element={<ScientistEdaPage />} />
          <Route path="datasets/:datasetId/files/:fileId/sessions/:sessionId/preview" element={<ScientistDatasetPreviewPage />} />
          <Route path="datasets/:datasetId/files/:fileId/train" element={<ScientistTrainingPage />} />
          <Route path="datasets/:datasetId/files/:fileId/train/validation" element={<ScientistTrainingPage trainingMode="validation" />} />
          <Route path="datasets/:datasetId/files/:fileId/train/reference" element={<ScientistTrainingPage trainingMode="reference" />} />
          <Route path="datasets/:datasetId/files/:fileId/predict" element={<ScientistPredictionPage />}>
            <Route path="forecasts/:forecastId" element={<ScientistForecastDetailPage />} />
          </Route>
        </Route>
      </Route>

      {/* Business User Portal */}
      <Route element={<ProtectedRoute allowedRoles={['business_user']} />}>
        <Route path="/business" element={<BusinessSharedResultsPage />} />
      </Route>

      {/* Fallback */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
