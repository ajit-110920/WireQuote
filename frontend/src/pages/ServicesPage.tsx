import { useEffect, useState, type FormEvent } from 'react'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { ServiceDetailModal } from '@/components/services/ServiceDetailModal'
import { ServiceFormModal } from '@/components/services/ServiceFormModal'
import { ServiceImportModal } from '@/components/services/ServiceImportModal'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  ApiError,
  archiveMaterialUnit,
  archiveService,
  archiveServiceCategory,
  bootstrapServiceDefaults,
  confirmServicesImport,
  createMaterialUnit,
  createService,
  createServiceCategory,
  downloadServiceTemplate,
  exportServicesExcel,
  fetchServiceCategories,
  fetchServiceUnits,
  fetchServices,
  previewServicesImport,
  restoreMaterialUnit,
  restoreService,
  restoreServiceCategory,
  updateMaterialUnit,
  updateService,
  updateServiceCategory,
} from '@/lib/api'
import type {
  MaterialUnitResponse,
  ServiceCategoryResponse,
  ServicePayload,
  ServiceResponse,
  ServiceSortField,
  ServiceStatusFilter,
  SortDirection,
} from '@/types/service'

const PAGE_SIZE = 10

type SortOption = `${ServiceSortField}:${SortDirection}`
type ActiveTab = 'catalogue' | 'metadata'

interface ServicesWorkspaceProps {
  companyId: string
  companyName: string
  currencyCode: string
  accessToken: string | null
  canManageCosts: boolean
  canEdit: boolean
  canArchive: boolean
  canImport: boolean
  canExport: boolean
  isViewer: boolean
}

function ServicesWorkspace({
  companyId,
  companyName,
  currencyCode,
  accessToken,
  canManageCosts,
  canEdit,
  canArchive,
  canImport,
  canExport,
  isViewer,
}: ServicesWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<ActiveTab>('catalogue')

  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState<ServiceStatusFilter>('active')
  const [sortOption, setSortOption] = useState<SortOption>('name:asc')
  const [page, setPage] = useState(1)
  const [reloadNonce, setReloadNonce] = useState(0)

  const [metadataNonce, setMetadataNonce] = useState(0)
  const [categories, setCategories] = useState<ServiceCategoryResponse[]>([])
  const [units, setUnits] = useState<MaterialUnitResponse[]>([])

  const requestKey = `${companyId}|${page}|${debouncedSearch}|${categoryFilter}|${statusFilter}|${sortOption}|${reloadNonce}`
  const [fetchState, setFetchState] = useState<{
    key: string
    services: ServiceResponse[]
    total: number
    totalPages: number
    error: string | null
  }>({
    key: '',
    services: [],
    total: 0,
    totalPages: 0,
    error: null,
  })

  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error'
    message: string
  } | null>(null)

  const [formOpen, setFormOpen] = useState(false)
  const [editingService, setEditingService] = useState<ServiceResponse | null>(
    null,
  )
  const [detailService, setDetailService] = useState<ServiceResponse | null>(
    null,
  )
  const [importOpen, setImportOpen] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [bootstrapping, setBootstrapping] = useState(false)

  // Metadata tab form states
  const [newCatName, setNewCatName] = useState('')
  const [newCatDesc, setNewCatDesc] = useState('')
  const [editingCatId, setEditingCatId] = useState<string | null>(null)
  const [editCatName, setEditCatName] = useState('')
  const [newUnitName, setNewUnitName] = useState('')
  const [newUnitSymbol, setNewUnitSymbol] = useState('')
  const [editingUnitId, setEditingUnitId] = useState<string | null>(null)
  const [editUnitName, setEditUnitName] = useState('')
  const [editUnitSymbol, setEditUnitSymbol] = useState('')

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim())
    }, 200)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  useEffect(() => {
    if (!accessToken || !companyId) {
      return
    }
    const controller = new AbortController()
    const metaStatus: ServiceStatusFilter =
      activeTab === 'metadata' ? 'all' : 'active'

    Promise.all([
      fetchServiceCategories(
        accessToken,
        companyId,
        metaStatus,
        controller.signal,
      ),
      fetchServiceUnits(accessToken, companyId, metaStatus, controller.signal),
    ])
      .then(([catRows, unitRows]) => {
        if (controller.signal.aborted) {
          return
        }
        setCategories(catRows)
        setUnits(unitRows)
      })
      .catch(() => {
        // Non-fatal metadata load errors surface during main services fetch if unreachable
      })

    return () => controller.abort()
  }, [accessToken, companyId, activeTab, metadataNonce])

  useEffect(() => {
    if (!accessToken || !companyId) {
      return
    }

    const controller = new AbortController()
    const [sortBy, sortDir] = sortOption.split(':') as [
      ServiceSortField,
      SortDirection,
    ]

    fetchServices(
      accessToken,
      companyId,
      {
        page,
        pageSize: PAGE_SIZE,
        search: debouncedSearch || undefined,
        categoryId: categoryFilter || undefined,
        status: statusFilter,
        sortBy,
        sortDir,
      },
      controller.signal,
    )
      .then((result) => {
        if (controller.signal.aborted) {
          return
        }
        setFetchState({
          key: requestKey,
          services: result.items,
          total: result.total,
          totalPages: result.total_pages,
          error: null,
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }
        if (error instanceof DOMException && error.name === 'AbortError') {
          return
        }
        const message =
          error instanceof ApiError || error instanceof Error
            ? error.message
            : 'Unable to load labour & services catalogue.'
        setFetchState({
          key: requestKey,
          services: [],
          total: 0,
          totalPages: 0,
          error: message,
        })
      })

    return () => controller.abort()
  }, [
    accessToken,
    companyId,
    debouncedSearch,
    categoryFilter,
    page,
    requestKey,
    sortOption,
    statusFilter,
  ])

  const loading = Boolean(accessToken && companyId) && fetchState.key !== requestKey
  const loadError = fetchState.key === requestKey ? fetchState.error : null
  const services = fetchState.services
  const total = fetchState.total
  const totalPages = fetchState.totalPages

  const activeCategories = categories.filter((c) => c.is_active)
  const activeUnits = units.filter((u) => u.is_active)

  const hasSearchOrScopedFilters =
    debouncedSearch.length > 0 || categoryFilter !== ''
  const hasActiveFilters = hasSearchOrScopedFilters || statusFilter !== 'active'

  const handleServiceSubmit = async (payload: ServicePayload) => {
    if (!accessToken) {
      throw new Error('Your session has expired. Please sign in again.')
    }
    if (editingService) {
      const updated = await updateService(
        accessToken,
        companyId,
        editingService.id,
        payload,
      )
      setFeedback({
        type: 'success',
        message: `Service "${updated.name}" updated.`,
      })
      if (detailService?.id === updated.id) {
        setDetailService(updated)
      }
    } else {
      const created = await createService(accessToken, companyId, payload)
      setFeedback({
        type: 'success',
        message: `Service "${created.name}" added.`,
      })
    }
    setFormOpen(false)
    setEditingService(null)
    setPage(1)
    setReloadNonce((n) => n + 1)
  }

  const handleArchive = async (service: ServiceResponse) => {
    if (!accessToken) {
      return
    }
    const archived = await archiveService(accessToken, companyId, service.id)
    setDetailService(null)
    setFeedback({
      type: 'success',
      message: `Service "${archived.name}" archived.`,
    })
    setReloadNonce((n) => n + 1)
  }

  const handleRestore = async (service: ServiceResponse) => {
    if (!accessToken) {
      return
    }
    const restored = await restoreService(accessToken, companyId, service.id)
    setDetailService(restored)
    setFeedback({
      type: 'success',
      message: `Service "${restored.name}" restored.`,
    })
    setReloadNonce((n) => n + 1)
  }

  const handleExport = async () => {
    if (!accessToken || !canExport) {
      return
    }
    setFeedback(null)
    setExporting(true)
    try {
      await exportServicesExcel(accessToken, companyId, statusFilter)
      setFeedback({
        type: 'success',
        message: 'Services Excel export downloaded.',
      })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Unable to export services Excel workbook.',
      })
    } finally {
      setExporting(false)
    }
  }

  const handleBootstrapDefaults = async () => {
    if (!accessToken || !canEdit) {
      return
    }
    setFeedback(null)
    setBootstrapping(true)
    try {
      const res = await bootstrapServiceDefaults(accessToken, companyId)
      setFeedback({
        type: 'success',
        message: `Starter service metadata initialized (${res.categories_added} categories, ${res.units_added} shared units added).`,
      })
      setMetadataNonce((n) => n + 1)
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Unable to initialize starter categories and units.',
      })
    } finally {
      setBootstrapping(false)
    }
  }

  const handleCreateCategory = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!accessToken || !newCatName.trim()) {
      return
    }
    setFeedback(null)
    try {
      const created = await createServiceCategory(accessToken, companyId, {
        name: newCatName.trim(),
        description: newCatDesc.trim() || null,
      })
      setNewCatName('')
      setNewCatDesc('')
      setFeedback({
        type: 'success',
        message: `Service category "${created.name}" created.`,
      })
      setMetadataNonce((n) => n + 1)
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Unable to create service category.',
      })
    }
  }

  const handleSaveCategoryEdit = async (catId: string) => {
    if (!accessToken || !editCatName.trim()) {
      return
    }
    try {
      const updated = await updateServiceCategory(accessToken, companyId, catId, {
        name: editCatName.trim(),
      })
      setEditingCatId(null)
      setFeedback({
        type: 'success',
        message: `Service category "${updated.name}" updated.`,
      })
      setMetadataNonce((n) => n + 1)
      setReloadNonce((n) => n + 1)
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Unable to update service category.',
      })
    }
  }

  const handleCreateUnit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!accessToken || !newUnitName.trim() || !newUnitSymbol.trim()) {
      return
    }
    setFeedback(null)
    try {
      const created = await createMaterialUnit(accessToken, companyId, {
        name: newUnitName.trim(),
        symbol: newUnitSymbol.trim(),
      })
      setNewUnitName('')
      setNewUnitSymbol('')
      setFeedback({
        type: 'success',
        message: `Shared measurement unit "${created.name} (${created.symbol})" created.`,
      })
      setMetadataNonce((n) => n + 1)
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Unable to create measurement unit.',
      })
    }
  }

  const handleSaveUnitEdit = async (unitId: string) => {
    if (!accessToken || !editUnitName.trim() || !editUnitSymbol.trim()) {
      return
    }
    try {
      const updated = await updateMaterialUnit(accessToken, companyId, unitId, {
        name: editUnitName.trim(),
        symbol: editUnitSymbol.trim(),
      })
      setEditingUnitId(null)
      setFeedback({
        type: 'success',
        message: `Measurement unit "${updated.name} (${updated.symbol})" updated.`,
      })
      setMetadataNonce((n) => n + 1)
      setReloadNonce((n) => n + 1)
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Unable to update measurement unit.',
      })
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#192943]">
            Labour & Services
          </h1>
          <p className="mt-1 text-sm text-[#566982]">
            Manage electrical installation tasks, labour rates, SAC codes, and
            GST for <span className="font-medium text-slate-800">{companyName}</span>.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canExport && (
            <Button
              variant="outline"
              size="sm"
              loading={exporting}
              onClick={() => void handleExport()}
            >
              Export Excel
            </Button>
          )}
          {canImport && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setFeedback(null)
                setImportOpen(true)
              }}
            >
              Import Excel
            </Button>
          )}
          {canEdit && (
            <Button
              size="sm"
              onClick={() => {
                setFeedback(null)
                setEditingService(null)
                setFormOpen(true)
              }}
            >
              Add Service
            </Button>
          )}
        </div>
      </div>

      {isViewer && (
        <Alert variant="info" title="Read-only catalogue access">
          Your viewer role can browse service specifications and client rates.
          Internal cost rates, exports, and editing are disabled.
        </Alert>
      )}

      {!isViewer && !canManageCosts && (
        <Alert variant="info" title="Estimator pricing visibility">
          You can add, edit, and export permitted services. Confidential
          internal costs, archive/restore actions, and bulk imports are
          restricted to company owners and admins.
        </Alert>
      )}

      {feedback && (
        <Alert
          variant={feedback.type === 'success' ? 'success' : 'error'}
          title={feedback.type === 'success' ? 'Success' : 'Action failed'}
        >
          {feedback.message}
        </Alert>
      )}

      {/* Workspace Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#DFE6EF] pb-3">
        <div className="flex items-center gap-2" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'catalogue'}
            onClick={() => setActiveTab('catalogue')}
            className={`rounded-lg px-3.5 py-2 text-sm font-medium cursor-pointer transition-colors ${
              activeTab === 'catalogue'
                ? 'bg-[#225BDC] text-white'
                : 'text-[#566982] hover:bg-slate-100'
            }`}
          >
            Service Catalogue
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'metadata'}
            onClick={() => setActiveTab('metadata')}
            className={`rounded-lg px-3.5 py-2 text-sm font-medium cursor-pointer transition-colors ${
              activeTab === 'metadata'
                ? 'bg-[#225BDC] text-white'
                : 'text-[#566982] hover:bg-slate-100'
            }`}
          >
            Categories & Units ({categories.length} / {units.length})
          </button>
        </div>

        {canEdit && (
          <Button
            variant="outline"
            size="sm"
            loading={bootstrapping}
            onClick={() => void handleBootstrapDefaults()}
          >
            Add Starter Categories & Units
          </Button>
        )}
      </div>

      {activeTab === 'catalogue' ? (
        <div className="space-y-4">
          {/* Search & Filters */}
          <div className="grid grid-cols-1 gap-3 rounded-xl border border-[#DFE6EF] bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-5">
            <div className="lg:col-span-2">
              <label
                htmlFor="service-search-input"
                className="block text-xs font-medium text-[#566982] mb-1"
              >
                Search services
              </label>
              <input
                id="service-search-input"
                type="search"
                value={searchInput}
                onChange={(e) => {
                  setSearchInput(e.target.value)
                  setPage(1)
                }}
                placeholder="Search by task name, code, SAC, or scope..."
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              />
            </div>

            <div>
              <label
                htmlFor="service-category-filter"
                className="block text-xs font-medium text-[#566982] mb-1"
              >
                Filter by category
              </label>
              <select
                id="service-category-filter"
                value={categoryFilter}
                onChange={(e) => {
                  setCategoryFilter(e.target.value)
                  setPage(1)
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              >
                <option value="">All categories</option>
                {activeCategories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="service-status-filter"
                className="block text-xs font-medium text-[#566982] mb-1"
              >
                Filter by status
              </label>
              <select
                id="service-status-filter"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value as ServiceStatusFilter)
                  setPage(1)
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              >
                <option value="active">Active</option>
                <option value="archived">Archived</option>
                <option value="all">All</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="service-sort-select"
                className="block text-xs font-medium text-[#566982] mb-1"
              >
                Sort by
              </label>
              <select
                id="service-sort-select"
                value={sortOption}
                onChange={(e) => {
                  setSortOption(e.target.value as SortOption)
                  setPage(1)
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              >
                <option value="name:asc">Name (A-Z)</option>
                <option value="name:desc">Name (Z-A)</option>
                <option value="selling_price:asc">Selling Rate (Low-High)</option>
                <option value="selling_price:desc">Selling Rate (High-Low)</option>
                <option value="created_at:desc">Recently Added</option>
              </select>
            </div>
          </div>

          {loadError && (
            <Alert variant="error" title="Could not load services catalogue">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>{loadError}</span>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setReloadNonce((n) => n + 1)}
                >
                  Retry
                </Button>
              </div>
            </Alert>
          )}

          {loading ? (
            <div className="rounded-xl border border-[#DFE6EF] bg-white p-8 text-center">
              <p role="status" className="text-sm text-[#566982]">
                Loading labour & services catalogue...
              </p>
            </div>
          ) : services.length === 0 ? (
            <div className="rounded-xl border border-[#DFE6EF] bg-white p-10 text-center space-y-3">
              <h2 className="text-base font-semibold text-[#192943]">
                {hasActiveFilters
                  ? 'No services match your filters'
                  : 'No labour or service items recorded yet'}
              </h2>
              <p className="text-sm text-[#566982] max-w-md mx-auto">
                {hasActiveFilters
                  ? 'Try adjusting search terms, category filter, or status filter.'
                  : 'Add electrical labour tasks and installation rates directly or import them from a prepared Excel workbook.'}
              </p>
              <div className="flex flex-wrap items-center justify-center gap-2">
                {hasActiveFilters && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setSearchInput('')
                      setDebouncedSearch('')
                      setCategoryFilter('')
                      setStatusFilter('active')
                      setPage(1)
                    }}
                  >
                    Clear Filters
                  </Button>
                )}
                {canEdit && !hasActiveFilters && (
                  <Button
                    size="sm"
                    onClick={() => {
                      setEditingService(null)
                      setFormOpen(true)
                    }}
                  >
                    Add First Service
                  </Button>
                )}
              </div>
            </div>
          ) : (
            <div className="overflow-hidden rounded-xl border border-[#DFE6EF] bg-white shadow-sm">
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-sm">
                  <thead className="bg-[#F5F7FB] text-left text-xs font-semibold uppercase tracking-wider text-[#566982]">
                    <tr>
                      <th className="px-4 py-3">Service / Task</th>
                      <th className="px-4 py-3">Category</th>
                      {canManageCosts && <th className="px-4 py-3">Internal Cost</th>}
                      <th className="px-4 py-3">Selling Rate</th>
                      <th className="px-4 py-3">GST</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 bg-white">
                    {services.map((srv) => (
                      <tr key={srv.id} className="hover:bg-[#F5F7FB]/75">
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => setDetailService(srv)}
                            className="font-medium text-[#192943] hover:underline text-left cursor-pointer"
                          >
                            {srv.name}
                          </button>
                          <div className="mt-0.5 flex flex-wrap gap-2 text-xs text-[#566982]">
                            {srv.service_code && (
                              <span className="font-mono">{srv.service_code}</span>
                            )}
                            {srv.sac_code && <span>SAC {srv.sac_code}</span>}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-slate-700">
                          {srv.category_name || '—'}
                        </td>
                        {canManageCosts && (
                          <td className="px-4 py-3 font-medium text-slate-700">
                            {srv.cost_price !== null &&
                            srv.cost_price !== undefined
                              ? `${currencyCode} ${srv.cost_price}`
                              : '—'}
                          </td>
                        )}
                        <td className="px-4 py-3 font-medium text-[#192943]">
                          {currencyCode} {srv.selling_price}
                          {srv.unit_symbol && (
                            <span className="text-xs font-normal text-[#566982]">
                              {' '}
                              / {srv.unit_symbol}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-slate-700">
                          {srv.gst_rate}%
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${
                              srv.is_active
                                ? 'border border-emerald-200 bg-emerald-50 text-emerald-800'
                                : 'border border-amber-200 bg-amber-50 text-amber-800'
                            }`}
                          >
                            {srv.is_active ? 'Active' : 'Archived'}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setDetailService(srv)}
                            >
                              View
                            </Button>
                            {canEdit && (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => {
                                  setEditingService(srv)
                                  setFormOpen(true)
                                }}
                              >
                                Edit
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Pagination */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#DFE6EF] px-4 py-3 text-xs text-[#566982]">
                <span>
                  Showing {(page - 1) * PAGE_SIZE + 1}-
                  {Math.min(page * PAGE_SIZE, total)} of {total} services
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    Previous
                  </Button>
                  <span>
                    Page {page} of {Math.max(totalPages, 1)}
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          {/* Service Categories Panel */}
          <div className="rounded-xl border border-[#DFE6EF] bg-white p-5 shadow-sm space-y-4">
            <div>
              <h2 className="text-base font-semibold text-[#192943]">
                Service Categories
              </h2>
              <p className="text-xs text-[#566982]">
                Company-specific labour and electrical service groupings.
              </p>
            </div>

            {canEdit && (
              <form
                onSubmit={(e) => void handleCreateCategory(e)}
                className="flex flex-wrap gap-2"
              >
                <input
                  type="text"
                  value={newCatName}
                  onChange={(e) => setNewCatName(e.target.value)}
                  placeholder="New service category name"
                  aria-label="New service category name"
                  required
                  className="flex-1 min-w-[160px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                />
                <input
                  type="text"
                  value={newCatDesc}
                  onChange={(e) => setNewCatDesc(e.target.value)}
                  placeholder="Optional description"
                  aria-label="New service category description"
                  className="flex-1 min-w-[140px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                />
                <Button type="submit" size="sm">
                  Add Category
                </Button>
              </form>
            )}

            <ul className="divide-y divide-slate-200 text-sm">
              {categories.length === 0 ? (
                <li className="py-4 text-xs text-[#566982]">
                  No service categories yet.
                </li>
              ) : (
                categories.map((cat) => (
                  <li
                    key={cat.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                  >
                    {editingCatId === cat.id ? (
                      <div className="flex flex-1 items-center gap-2">
                        <input
                          type="text"
                          value={editCatName}
                          onChange={(e) => setEditCatName(e.target.value)}
                          aria-label="Edit service category name"
                          className="flex-1 rounded border border-slate-300 px-2 py-1 text-sm"
                        />
                        <Button
                          size="sm"
                          onClick={() => void handleSaveCategoryEdit(cat.id)}
                        >
                          Save
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setEditingCatId(null)}
                        >
                          Cancel
                        </Button>
                      </div>
                    ) : (
                      <>
                        <div>
                          <span className="font-medium text-[#192943]">
                            {cat.name}
                          </span>
                          {!cat.is_active && (
                            <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[11px] text-amber-800">
                              Archived
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1">
                          {canEdit && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => {
                                setEditingCatId(cat.id)
                                setEditCatName(cat.name)
                              }}
                            >
                              Rename
                            </Button>
                          )}
                          {canArchive &&
                            (cat.is_active ? (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() =>
                                  void archiveServiceCategory(
                                    accessToken!,
                                    companyId,
                                    cat.id,
                                  ).then(() => setMetadataNonce((n) => n + 1))
                                }
                              >
                                Archive
                              </Button>
                            ) : (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() =>
                                  void restoreServiceCategory(
                                    accessToken!,
                                    companyId,
                                    cat.id,
                                  ).then(() => setMetadataNonce((n) => n + 1))
                                }
                              >
                                Restore
                              </Button>
                            ))}
                        </div>
                      </>
                    )}
                  </li>
                ))
              )}
            </ul>
          </div>

          {/* Shared Measurement Units Panel */}
          <div className="rounded-xl border border-[#DFE6EF] bg-white p-5 shadow-sm space-y-4">
            <div>
              <h2 className="text-base font-semibold text-[#192943]">
                Shared Measurement Units
              </h2>
              <p className="text-xs text-[#566982]">
                Units such as Point (pt), Hour (hr), Day (day), Meter (m), and
                Job (job) are shared across materials and services.
              </p>
            </div>

            {canEdit && (
              <form
                onSubmit={(e) => void handleCreateUnit(e)}
                className="flex flex-wrap gap-2"
              >
                <input
                  type="text"
                  value={newUnitName}
                  onChange={(e) => setNewUnitName(e.target.value)}
                  placeholder="Unit name (e.g. Point)"
                  aria-label="New unit name"
                  required
                  className="flex-1 min-w-[140px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                />
                <input
                  type="text"
                  value={newUnitSymbol}
                  onChange={(e) => setNewUnitSymbol(e.target.value)}
                  placeholder="Symbol (e.g. pt)"
                  aria-label="New unit symbol"
                  required
                  className="w-32 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                />
                <Button type="submit" size="sm">
                  Add Unit
                </Button>
              </form>
            )}

            <ul className="divide-y divide-slate-200 text-sm">
              {units.length === 0 ? (
                <li className="py-4 text-xs text-[#566982]">
                  No measurement units yet.
                </li>
              ) : (
                units.map((unit) => (
                  <li
                    key={unit.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                  >
                    {editingUnitId === unit.id ? (
                      <div className="flex flex-1 items-center gap-2">
                        <input
                          type="text"
                          value={editUnitName}
                          onChange={(e) => setEditUnitName(e.target.value)}
                          aria-label="Edit unit name"
                          className="flex-1 rounded border border-slate-300 px-2 py-1 text-sm"
                        />
                        <input
                          type="text"
                          value={editUnitSymbol}
                          onChange={(e) => setEditUnitSymbol(e.target.value)}
                          aria-label="Edit unit symbol"
                          className="w-24 rounded border border-slate-300 px-2 py-1 text-sm"
                        />
                        <Button
                          size="sm"
                          onClick={() => void handleSaveUnitEdit(unit.id)}
                        >
                          Save
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setEditingUnitId(null)}
                        >
                          Cancel
                        </Button>
                      </div>
                    ) : (
                      <>
                        <div>
                          <span className="font-medium text-[#192943]">
                            {unit.name}
                          </span>{' '}
                          <span className="font-mono text-xs text-[#566982]">
                            ({unit.symbol})
                          </span>
                          {!unit.is_active && (
                            <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[11px] text-amber-800">
                              Archived
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1">
                          {canEdit && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => {
                                setEditingUnitId(unit.id)
                                setEditUnitName(unit.name)
                                setEditUnitSymbol(unit.symbol)
                              }}
                            >
                              Edit
                            </Button>
                          )}
                          {canArchive &&
                            (unit.is_active ? (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() =>
                                  void archiveMaterialUnit(
                                    accessToken!,
                                    companyId,
                                    unit.id,
                                  ).then(() => setMetadataNonce((n) => n + 1))
                                }
                              >
                                Archive
                              </Button>
                            ) : (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() =>
                                  void restoreMaterialUnit(
                                    accessToken!,
                                    companyId,
                                    unit.id,
                                  ).then(() => setMetadataNonce((n) => n + 1))
                                }
                              >
                                Restore
                              </Button>
                            ))}
                        </div>
                      </>
                    )}
                  </li>
                ))
              )}
            </ul>
          </div>
        </div>
      )}

      {formOpen && (
        <ServiceFormModal
          initialService={editingService}
          categories={activeCategories}
          units={activeUnits}
          currencyCode={currencyCode}
          canManageCosts={canManageCosts}
          onClose={() => {
            setFormOpen(false)
            setEditingService(null)
          }}
          onSubmit={handleServiceSubmit}
        />
      )}

      {detailService && (
        <ServiceDetailModal
          service={detailService}
          currencyCode={currencyCode}
          canManageCosts={canManageCosts}
          canEdit={canEdit}
          canArchive={canArchive}
          onClose={() => setDetailService(null)}
          onEdit={(srv) => {
            setDetailService(null)
            setEditingService(srv)
            setFormOpen(true)
          }}
          onArchive={handleArchive}
          onRestore={handleRestore}
        />
      )}

      {importOpen && accessToken && (
        <ServiceImportModal
          onDownloadTemplate={() =>
            downloadServiceTemplate(accessToken, companyId)
          }
          onPreviewFile={(file) =>
            previewServicesImport(accessToken, companyId, file)
          }
          onConfirmImport={(payload) =>
            confirmServicesImport(accessToken, companyId, payload)
          }
          onClose={() => setImportOpen(false)}
          onImportSuccess={(summary) => {
            setImportOpen(false)
            setFeedback({
              type: 'success',
              message: `Imported ${summary.inserted_count} service(s)${summary.skipped_duplicate_count > 0 ? ` (${summary.skipped_duplicate_count} existing duplicate(s) skipped safely)` : ''}.`,
            })
            setPage(1)
            setReloadNonce((n) => n + 1)
          }}
        />
      )}
    </div>
  )
}

export function ServicesPage() {
  const { session } = useAuth()
  const { activeCompanyId, activeCompany, activeMembership, activeRole } =
    useTenant()
  const resolvedCompany = activeCompany ?? activeMembership?.company ?? null

  const companyName = resolvedCompany?.name ?? 'Active Company'
  const currencyCode = resolvedCompany?.currency_code ?? 'USD'
  const canManageCosts = activeRole === 'owner' || activeRole === 'admin'
  const canEdit =
    activeRole === 'owner' ||
    activeRole === 'admin' ||
    activeRole === 'estimator'
  const canArchive = canManageCosts
  const canImport = canManageCosts
  const canExport = canEdit
  const isViewer = activeRole === 'viewer'

  return (
    <DashboardLayout>
      {activeCompanyId && resolvedCompany ? (
        <ServicesWorkspace
          key={activeCompanyId}
          companyId={activeCompanyId}
          companyName={companyName}
          currencyCode={currencyCode}
          accessToken={session?.access_token ?? null}
          canManageCosts={canManageCosts}
          canEdit={canEdit}
          canArchive={canArchive}
          canImport={canImport}
          canExport={canExport}
          isViewer={isViewer}
        />
      ) : null}
    </DashboardLayout>
  )
}
