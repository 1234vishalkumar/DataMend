import React from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppProvider, useApp } from '@/store/AppContext'
import { AppShell } from '@/components/layout/AppShell'
import { Spinner } from '@/components/ui'
import { AuthPage } from '@/pages/AuthPage'
import { OverviewPage } from '@/pages/OverviewPage'
import { DataSourcesPage } from '@/pages/DataSourcesPage'
import { DataPreparationPage } from '@/pages/DataPreparationPage'
import { DataQualityPage } from '@/pages/DataQualityPage'
import { DataAnalysisPage } from '@/pages/DataAnalysisPage'
import { VisualizationStudioPage } from '@/pages/VisualizationStudioPage'
import { DashboardsPage } from '@/pages/DashboardsPage'
import { SqlWorkspacePage } from '@/pages/SqlWorkspacePage'
import { ReportsPage } from '@/pages/ReportsPage'
import { CatalogPage } from '@/pages/CatalogPage'
import { SettingsPage } from '@/pages/SettingsPage'

function AppRoutes() {
  const { user, authLoading } = useApp()

  if (authLoading) {
    return (
      <div className="h-screen flex items-center justify-center bg-background">
        <Spinner label="Starting DataMend…" />
      </div>
    )
  }

  if (!user) return <AuthPage />

  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/data-sources" element={<DataSourcesPage />} />
        <Route path="/data-preparation" element={<DataPreparationPage />} />
        <Route path="/data-quality" element={<DataQualityPage />} />
        <Route path="/data-analysis" element={<DataAnalysisPage />} />
        <Route path="/visualizations" element={<VisualizationStudioPage />} />
        <Route path="/dashboards" element={<DashboardsPage />} />
        <Route path="/sql" element={<SqlWorkspacePage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/catalog" element={<CatalogPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AppProvider>
        <AppRoutes />
      </AppProvider>
    </BrowserRouter>
  )
}
