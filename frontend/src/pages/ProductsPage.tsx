import { useEffect, useState, type FormEvent } from 'react'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { MaterialDetailModal } from '@/components/materials/MaterialDetailModal'
import { MaterialFormModal } from '@/components/materials/MaterialFormModal'
import { MaterialImportModal } from '@/components/materials/MaterialImportModal'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  ApiError,
  archiveMaterial,
  archiveMaterialCategory,
  archiveMaterialUnit,
  bootstrapMaterialDefaults,
  confirmMaterialsImport,
  createMaterial,
  createMaterialCategory,
  createMaterialUnit,
  downloadMaterialTemplate,
  exportMaterialsExcel,
  fetchMaterialCategories,
  fetchMaterialUnits,
  fetchMaterials,
  previewMaterialsImport,
  restoreMaterial,
  restoreMaterialCategory,
  restoreMaterialUnit,
  updateMaterial,
  updateMaterialCategory,
  updateMaterialUnit,
} from '@/lib/api'
import type {
  MaterialCategoryResponse,
  MaterialPayload,
  MaterialResponse,
  MaterialSortField,
  MaterialStatusFilter,
  MaterialUnitResponse,
  SortDirection,
} from '@/types/material'

const PAGE_SIZE = 10

type SortOption = `${MaterialSortField}:${SortDirection}`
type ActiveTab = 'catalogue' | 'metadata'

interface ProductsWorkspaceProps {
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

function ProductsWorkspace({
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
}: ProductsWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<ActiveTab>('catalogue')

  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [brandFilter, setBrandFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState<MaterialStatusFilter>('active')
  const [sortOption, setSortOption] = useState<SortOption>('name:asc')
  const [page, setPage] = useState(1)
  const [reloadNonce, setReloadNonce] = useState(0)

  const [metadataNonce, setMetadataNonce] = useState(0)
  const [categories, setCategories] = useState<MaterialCategoryResponse[]>([])
  const [units, setUnits] = useState<MaterialUnitResponse[]>([])

  const requestKey = `${companyId}|${page}|${debouncedSearch}|${categoryFilter}|${brandFilter}|${statusFilter}|${sortOption}|${reloadNonce}`
  const [fetchState, setFetchState] = useState<{
    key: string
    materials: MaterialResponse[]
    availableBrands: string[]
    total: number
    totalPages: number
    error: string | null
  }>({
    key: '',
    materials: [],
    availableBrands: [],
    total: 0,
    totalPages: 0,
    error: null,
  })

  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error'
    message: string
  } | null>(null)

  const [formOpen, setFormOpen] = useState(false)
  const [editingMaterial, setEditingMaterial] =
    useState<MaterialResponse | null>(null)
  const [detailMaterial, setDetailMaterial] =
    useState<MaterialResponse | null>(null)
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
    const metaStatus: MaterialStatusFilter =
      activeTab === 'metadata' ? 'all' : 'active'

    Promise.all([
      fetchMaterialCategories(accessToken, companyId, metaStatus, controller.signal),
      fetchMaterialUnits(accessToken, companyId, metaStatus, controller.signal),
    ])
      .then(([catRows, unitRows]) => {
        if (controller.signal.aborted) {
          return
        }
        setCategories(catRows)
        setUnits(unitRows)
      })
      .catch(() => {
        // Non-fatal metadata load errors surface during main materials fetch if unreachable
      })

    return () => controller.abort()
  }, [accessToken, companyId, activeTab, metadataNonce])

  useEffect(() => {
    if (!accessToken || !companyId) {
      return
    }

    const controller = new AbortController()
    const [sortBy, sortDir] = sortOption.split(':') as [
      MaterialSortField,
      SortDirection,
    ]

    fetchMaterials(
      accessToken,
      companyId,
      {
        page,
        pageSize: PAGE_SIZE,
        search: debouncedSearch || undefined,
        categoryId: categoryFilter || undefined,
        brand: brandFilter || undefined,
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
          materials: result.items,
          availableBrands: result.available_brands,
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
            : 'Unable to load materials catalogue.'
        setFetchState({
          key: requestKey,
          materials: [],
          availableBrands: [],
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
    brandFilter,
    page,
    requestKey,
    sortOption,
    statusFilter,
  ])

  const loading = Boolean(accessToken && companyId) && fetchState.key !== requestKey
  const loadError = fetchState.key === requestKey ? fetchState.error : null
  const materials = fetchState.materials
  const availableBrands = fetchState.availableBrands
  const total = fetchState.total
  const totalPages = fetchState.totalPages

  const activeCategories = categories.filter((c) => c.is_active)
  const activeUnits = units.filter((u) => u.is_active)

  const hasSearchOrScopedFilters =
    debouncedSearch.length > 0 || categoryFilter !== '' || brandFilter !== ''
  const hasActiveFilters = hasSearchOrScopedFilters || statusFilter !== 'active'

  const handleMaterialSubmit = async (payload: MaterialPayload) => {
    if (!accessToken) {
      throw new Error('Your session has expired. Please sign in again.')
    }
    if (editingMaterial) {
      const updated = await updateMaterial(
        accessToken,
        companyId,
        editingMaterial.id,
        payload,
      )
      setFormOpen(false)
      setEditingMaterial(null)
      setFeedback({
        type: 'success',
        message: `Material "${updated.name}" updated.`,
      })
      setReloadNonce((v) => v + 1)
      return
    }

    const created = await createMaterial(accessToken, companyId, payload)
    setFormOpen(false)
    setPage(1)
    setFeedback({
      type: 'success',
      message: `Material "${created.name}" added.`,
    })
    setReloadNonce((v) => v + 1)
  }

  const handleArchiveMaterial = async (material: MaterialResponse) => {
    if (!accessToken) {
      throw new Error('Your session has expired. Please sign in again.')
    }
    const archived = await archiveMaterial(accessToken, companyId, material.id)
    setDetailMaterial(null)
    setFeedback({
      type: 'success',
      message: `Material "${archived.name}" archived.`,
    })
    if (materials.length === 1 && page > 1 && statusFilter === 'active') {
      setPage((c) => Math.max(1, c - 1))
    } else {
      setReloadNonce((v) => v + 1)
    }
  }

  const handleRestoreMaterial = async (material: MaterialResponse) => {
    if (!accessToken) {
      throw new Error('Your session has expired. Please sign in again.')
    }
    const restored = await restoreMaterial(accessToken, companyId, material.id)
    setDetailMaterial(null)
    setFeedback({
      type: 'success',
      message: `Material "${restored.name}" restored.`,
    })
    if (materials.length === 1 && page > 1 && statusFilter === 'archived') {
      setPage((c) => Math.max(1, c - 1))
    } else {
      setReloadNonce((v) => v + 1)
    }
  }

  const handleExport = async () => {
    if (!accessToken) {
      return
    }
    setFeedback(null)
    setExporting(true)
    try {
      await exportMaterialsExcel(accessToken, companyId, statusFilter)
      setFeedback({
        type: 'success',
        message: 'Materials catalogue exported to Excel.',
      })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error ? error.message : 'Unable to export catalogue.',
      })
    } finally {
      setExporting(false)
    }
  }

  const handleBootstrapDefaults = async () => {
    if (!accessToken) {
      return
    }
    setFeedback(null)
    setBootstrapping(true)
    try {
      const result = await bootstrapMaterialDefaults(accessToken, companyId)
      setMetadataNonce((v) => v + 1)
      setFeedback({
        type: 'success',
        message: `Loaded starter metadata (${result.categories_added} categories, ${result.units_added} units added).`,
      })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'Failed to load starter categories and units.',
      })
    } finally {
      setBootstrapping(false)
    }
  }

  const handleCreateCategory = async (e: FormEvent) => {
    e.preventDefault()
    if (!accessToken || !newCatName.trim()) return
    setFeedback(null)
    try {
      const created = await createMaterialCategory(accessToken, companyId, {
        name: newCatName.trim(),
        description: newCatDesc.trim() || null,
      })
      setNewCatName('')
      setNewCatDesc('')
      setMetadataNonce((v) => v + 1)
      setFeedback({ type: 'success', message: `Category "${created.name}" added.` })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message: error instanceof Error ? error.message : 'Unable to add category.',
      })
    }
  }

  const handleSaveCategoryEdit = async (categoryId: string) => {
    if (!accessToken || !editCatName.trim()) return
    setFeedback(null)
    try {
      const updated = await updateMaterialCategory(accessToken, companyId, categoryId, {
        name: editCatName.trim(),
      })
      setEditingCatId(null)
      setMetadataNonce((v) => v + 1)
      setReloadNonce((v) => v + 1)
      setFeedback({ type: 'success', message: `Category "${updated.name}" updated.` })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message: error instanceof Error ? error.message : 'Unable to update category.',
      })
    }
  }

  const handleCreateUnit = async (e: FormEvent) => {
    e.preventDefault()
    if (!accessToken || !newUnitName.trim() || !newUnitSymbol.trim()) return
    setFeedback(null)
    try {
      const created = await createMaterialUnit(accessToken, companyId, {
        name: newUnitName.trim(),
        symbol: newUnitSymbol.trim(),
      })
      setNewUnitName('')
      setNewUnitSymbol('')
      setMetadataNonce((v) => v + 1)
      setFeedback({ type: 'success', message: `Unit "${created.name}" added.` })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message: error instanceof Error ? error.message : 'Unable to add unit.',
      })
    }
  }

  const handleSaveUnitEdit = async (unitId: string) => {
    if (!accessToken || !editUnitName.trim() || !editUnitSymbol.trim()) return
    setFeedback(null)
    try {
      const updated = await updateMaterialUnit(accessToken, companyId, unitId, {
        name: editUnitName.trim(),
        symbol: editUnitSymbol.trim(),
      })
      setEditingUnitId(null)
      setMetadataNonce((v) => v + 1)
      setReloadNonce((v) => v + 1)
      setFeedback({ type: 'success', message: `Unit "${updated.name}" updated.` })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message: error instanceof Error ? error.message : 'Unable to update unit.',
      })
    }
  }

  const handleToggleCategoryArchive = async (cat: MaterialCategoryResponse) => {
    if (!accessToken) return
    setFeedback(null)
    try {
      const updated = cat.is_active
        ? await archiveMaterialCategory(accessToken, companyId, cat.id)
        : await restoreMaterialCategory(accessToken, companyId, cat.id)
      setMetadataNonce((v) => v + 1)
      setFeedback({
        type: 'success',
        message: `Category "${updated.name}" ${updated.is_active ? 'restored' : 'archived'}.`,
      })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error ? error.message : 'Unable to update category.',
      })
    }
  }

  const handleToggleUnitArchive = async (unit: MaterialUnitResponse) => {
    if (!accessToken) return
    setFeedback(null)
    try {
      const updated = unit.is_active
        ? await archiveMaterialUnit(accessToken, companyId, unit.id)
        : await restoreMaterialUnit(accessToken, companyId, unit.id)
      setMetadataNonce((v) => v + 1)
      setFeedback({
        type: 'success',
        message: `Unit "${updated.name}" ${updated.is_active ? 'restored' : 'archived'}.`,
      })
    } catch (error: unknown) {
      setFeedback({
        type: 'error',
        message:
          error instanceof Error ? error.message : 'Unable to update unit.',
      })
    }
  }

  const handleResetFilters = () => {
    setSearchInput('')
    setDebouncedSearch('')
    setCategoryFilter('')
    setBrandFilter('')
    setStatusFilter('active')
    setSortOption('name:asc')
    setPage(1)
  }

  const startItem = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1
  const endItem = Math.min(page * PAGE_SIZE, total)

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 rounded-xl border border-[#DFE6EF] bg-white p-6 shadow-sm sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight text-[#192943]">
              Products & Materials
            </h1>
            <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
              {companyName}
            </span>
          </div>
          <p className="mt-1 text-sm text-[#566982]">
            Manage electrical catalogue items, units, categories, and pricing in{' '}
            {currencyCode}.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canExport && (
            <Button
              type="button"
              variant="outline"
              loading={exporting}
              onClick={() => void handleExport()}
            >
              Export Excel
            </Button>
          )}
          {canImport && (
            <Button
              type="button"
              variant="outline"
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
              type="button"
              onClick={() => {
                setFeedback(null)
                setEditingMaterial(null)
                setFormOpen(true)
              }}
            >
              Add Material
            </Button>
          )}
        </div>
      </div>

      {isViewer && (
        <Alert variant="info">
          You have read-only viewer access in {companyName}. Purchase prices,
          exports, and catalogue edits are restricted.
        </Alert>
      )}

      {feedback && (
        <Alert variant={feedback.type === 'success' ? 'success' : 'error'}>
          {feedback.message}
        </Alert>
      )}

      <div
        role="tablist"
        aria-label="Catalogue sections"
        className="flex border-b border-[#DFE6EF] gap-2"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'catalogue'}
          onClick={() => setActiveTab('catalogue')}
          className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors cursor-pointer ${
            activeTab === 'catalogue'
              ? 'border-slate-900 text-[#192943]'
              : 'border-transparent text-[#566982] hover:text-[#192943]'
          }`}
        >
          Materials Catalogue
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'metadata'}
          onClick={() => setActiveTab('metadata')}
          className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors cursor-pointer ${
            activeTab === 'metadata'
              ? 'border-slate-900 text-[#192943]'
              : 'border-transparent text-[#566982] hover:text-[#192943]'
          }`}
        >
          Categories & Units
        </button>
      </div>

      {activeTab === 'catalogue' ? (
        <>
          <div className="rounded-xl border border-[#DFE6EF] bg-white p-4 shadow-sm">
            <div className="grid gap-3 md:grid-cols-12">
              <div className="md:col-span-4">
                <label htmlFor="material-search" className="sr-only">
                  Search materials
                </label>
                <input
                  id="material-search"
                  type="search"
                  value={searchInput}
                  onChange={(e) => {
                    setSearchInput(e.target.value)
                    setPage(1)
                  }}
                  placeholder="Search name, SKU, brand, model, specs, HSN..."
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] placeholder:text-slate-400 focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
                />
              </div>

              <div className="md:col-span-2">
                <label htmlFor="material-category-filter" className="sr-only">
                  Filter by category
                </label>
                <select
                  id="material-category-filter"
                  value={categoryFilter}
                  onChange={(e) => {
                    setCategoryFilter(e.target.value)
                    setPage(1)
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
                >
                  <option value="">All categories</option>
                  {activeCategories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="md:col-span-2">
                <label htmlFor="material-brand-filter" className="sr-only">
                  Filter by brand
                </label>
                <select
                  id="material-brand-filter"
                  value={brandFilter}
                  onChange={(e) => {
                    setBrandFilter(e.target.value)
                    setPage(1)
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
                >
                  <option value="">All brands</option>
                  {availableBrands.map((b) => (
                    <option key={b} value={b}>
                      {b}
                    </option>
                  ))}
                </select>
              </div>

              <div className="md:col-span-2">
                <label htmlFor="material-status-filter" className="sr-only">
                  Filter by status
                </label>
                <select
                  id="material-status-filter"
                  value={statusFilter}
                  onChange={(e) => {
                    setStatusFilter(e.target.value as MaterialStatusFilter)
                    setPage(1)
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
                >
                  <option value="active">Active</option>
                  <option value="archived">Archived</option>
                  <option value="all">All statuses</option>
                </select>
              </div>

              <div className="md:col-span-2">
                <label htmlFor="material-sort" className="sr-only">
                  Sort materials
                </label>
                <select
                  id="material-sort"
                  value={sortOption}
                  onChange={(e) => {
                    setSortOption(e.target.value as SortOption)
                    setPage(1)
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
                >
                  <option value="name:asc">Name (A–Z)</option>
                  <option value="name:desc">Name (Z–A)</option>
                  <option value="selling_price:asc">Price (Low–High)</option>
                  <option value="selling_price:desc">Price (High–Low)</option>
                  <option value="created_at:desc">Newest first</option>
                </select>
              </div>
            </div>
          </div>

          {loadError ? (
            <div className="rounded-xl border border-rose-200 bg-white p-6 shadow-sm">
              <Alert variant="error" title="Could not load materials">
                {loadError}
              </Alert>
              <div className="mt-4">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setReloadNonce((v) => v + 1)}
                >
                  Retry
                </Button>
              </div>
            </div>
          ) : loading ? (
            <div
              className="rounded-xl border border-[#DFE6EF] bg-white p-10 text-center shadow-sm"
              role="status"
              aria-live="polite"
            >
              <div className="mx-auto h-7 w-7 animate-spin rounded-full border-2 border-slate-300 border-t-amber-600" />
              <p className="mt-3 text-sm font-medium text-[#566982]">
                Loading materials…
              </p>
            </div>
          ) : materials.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center shadow-sm">
              <h2 className="text-base font-semibold text-[#192943]">
                {hasSearchOrScopedFilters
                  ? 'No matching materials'
                  : statusFilter === 'archived'
                    ? 'No archived materials'
                    : 'No materials yet'}
              </h2>
              <p className="mt-1 text-sm text-[#566982]">
                {hasActiveFilters
                  ? 'Try adjusting your search or filter criteria.'
                  : 'Add electrical items manually or import from an Excel (.xlsx) workbook.'}
              </p>
              <div className="mt-5 flex flex-wrap justify-center gap-3">
                {hasActiveFilters && (
                  <Button
                    type="button"
                    variant="outline"
                    onClick={handleResetFilters}
                  >
                    Reset Filters
                  </Button>
                )}
                {!hasActiveFilters && canEdit && (
                  <>
                    <Button
                      type="button"
                      onClick={() => {
                        setEditingMaterial(null)
                        setFormOpen(true)
                      }}
                    >
                      Add Material
                    </Button>
                    {categories.length === 0 && units.length === 0 && (
                      <Button
                        type="button"
                        variant="outline"
                        loading={bootstrapping}
                        onClick={() => void handleBootstrapDefaults()}
                      >
                        Load Starter Categories & Units
                      </Button>
                    )}
                  </>
                )}
              </div>
            </div>
          ) : (
            <div className="overflow-hidden rounded-xl border border-[#DFE6EF] bg-white shadow-sm">
              <div className="hidden border-b border-[#DFE6EF] bg-[#F5F7FB] px-5 py-3 text-xs font-semibold uppercase tracking-wide text-[#566982] md:grid md:grid-cols-12 md:gap-4">
                <div className="md:col-span-4">Material / SKU</div>
                <div className="md:col-span-2">Category & Unit</div>
                <div className="md:col-span-2">Brand / Model</div>
                <div className="md:col-span-2">Pricing</div>
                <div className="text-right md:col-span-2">Actions</div>
              </div>

              <ul className="divide-y divide-slate-200">
                {materials.map((item) => (
                  <li
                    key={item.id}
                    className="grid grid-cols-1 gap-3 px-5 py-4 transition-colors hover:bg-[#F5F7FB]/70 md:grid-cols-12 md:items-center md:gap-4"
                  >
                    <div className="md:col-span-4">
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setDetailMaterial(item)}
                          className="text-left text-sm font-semibold text-[#192943] hover:text-amber-700 cursor-pointer"
                        >
                          {item.name}
                        </button>
                        {!item.is_active && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                            Archived
                          </span>
                        )}
                      </div>
                      {item.material_code && (
                        <p className="mt-0.5 font-mono text-xs text-[#566982]">
                          {item.material_code}
                        </p>
                      )}
                    </div>

                    <div className="text-xs text-slate-700 md:col-span-2">
                      <p>{item.category_name || 'Uncategorized'}</p>
                      <p className="text-[#566982]">
                        {item.unit_symbol
                          ? `${item.unit_name} (${item.unit_symbol})`
                          : 'No unit'}
                      </p>
                    </div>

                    <div className="text-xs text-slate-700 md:col-span-2">
                      <p>{item.brand || '—'}</p>
                      <p className="text-[#566982]">{item.model_number || '—'}</p>
                    </div>

                    <div className="text-xs text-slate-800 md:col-span-2">
                      <p className="font-semibold">
                        {currencyCode} {item.selling_price}{' '}
                        <span className="font-normal text-[#566982]">
                          (+{item.gst_rate}% GST)
                        </span>
                      </p>
                      {canManageCosts && (
                        <p className="text-amber-800">
                          Cost:{' '}
                          {item.purchase_price !== null &&
                          item.purchase_price !== undefined
                            ? `${currencyCode} ${item.purchase_price}`
                            : '—'}
                        </p>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 md:col-span-2 md:justify-end">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setDetailMaterial(item)}
                      >
                        View
                      </Button>
                      {canEdit && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            setFeedback(null)
                            setDetailMaterial(null)
                            setEditingMaterial(item)
                            setFormOpen(true)
                          }}
                        >
                          Edit
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>

              <div className="flex flex-col gap-3 border-t border-[#DFE6EF] bg-[#F5F7FB] px-5 py-3 text-xs text-[#566982] sm:flex-row sm:items-center sm:justify-between">
                <span>
                  Showing {startItem}–{endItem} of {total} material
                  {total === 1 ? '' : 's'}
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={page <= 1}
                    onClick={() => setPage((c) => Math.max(1, c - 1))}
                  >
                    Previous
                  </Button>
                  <span className="px-2 font-medium text-slate-700">
                    Page {page} of {Math.max(1, totalPages)}
                  </span>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={page >= totalPages}
                    onClick={() => setPage((c) => c + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </div>
          )}
        </>
      ) : (
        <div className="space-y-6">
          {canEdit && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#DFE6EF] bg-white p-4 shadow-sm">
              <p className="text-sm text-slate-700">
                Manage custom electrical categories and units of measure for{' '}
                <strong>{companyName}</strong>.
              </p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                loading={bootstrapping}
                onClick={() => void handleBootstrapDefaults()}
              >
                Load Starter Categories & Units
              </Button>
            </div>
          )}

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {/* Categories Panel */}
            <div className="rounded-xl border border-[#DFE6EF] bg-white p-5 shadow-sm space-y-4">
              <h2 className="text-base font-semibold text-[#192943]">
                Material Categories ({categories.length})
              </h2>

              {canEdit && (
                <form
                  onSubmit={(e) => void handleCreateCategory(e)}
                  className="flex flex-wrap gap-2"
                >
                  <input
                    aria-label="New category name"
                    value={newCatName}
                    onChange={(e) => setNewCatName(e.target.value)}
                    placeholder="New category name"
                    className="flex-1 min-w-[160px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <input
                    aria-label="New category description"
                    value={newCatDesc}
                    onChange={(e) => setNewCatDesc(e.target.value)}
                    placeholder="Description (optional)"
                    className="flex-1 min-w-[160px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <Button type="submit" size="sm">
                    Add Category
                  </Button>
                </form>
              )}

              <ul className="divide-y divide-slate-200">
                {categories.map((cat) => (
                  <li
                    key={cat.id}
                    className="flex items-center justify-between gap-2 py-2.5 text-sm"
                  >
                    {editingCatId === cat.id ? (
                      <div className="flex flex-1 items-center gap-2">
                        <input
                          aria-label="Edit category name"
                          value={editCatName}
                          onChange={(e) => setEditCatName(e.target.value)}
                          className="flex-1 rounded border border-slate-300 px-2 py-1 text-sm"
                        />
                        <Button
                          size="sm"
                          onClick={() => void handleSaveCategoryEdit(cat.id)}
                        >
                          Save
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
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
                            <span className="ml-2 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] text-amber-800">
                              Archived
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          {canEdit && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                setEditingCatId(cat.id)
                                setEditCatName(cat.name)
                              }}
                            >
                              Edit
                            </Button>
                          )}
                          {canArchive && (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => void handleToggleCategoryArchive(cat)}
                            >
                              {cat.is_active ? 'Archive' : 'Restore'}
                            </Button>
                          )}
                        </div>
                      </>
                    )}
                  </li>
                ))}
                {categories.length === 0 && (
                  <li className="py-4 text-sm text-[#566982]">
                    No categories configured yet.
                  </li>
                )}
              </ul>
            </div>

            {/* Units Panel */}
            <div className="rounded-xl border border-[#DFE6EF] bg-white p-5 shadow-sm space-y-4">
              <h2 className="text-base font-semibold text-[#192943]">
                Units of Measure ({units.length})
              </h2>

              {canEdit && (
                <form
                  onSubmit={(e) => void handleCreateUnit(e)}
                  className="flex flex-wrap gap-2"
                >
                  <input
                    aria-label="New unit name"
                    value={newUnitName}
                    onChange={(e) => setNewUnitName(e.target.value)}
                    placeholder="Unit name (e.g. Meter)"
                    className="flex-1 min-w-[140px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <input
                    aria-label="New unit symbol"
                    value={newUnitSymbol}
                    onChange={(e) => setNewUnitSymbol(e.target.value)}
                    placeholder="Symbol (e.g. m)"
                    className="w-32 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                  />
                  <Button type="submit" size="sm">
                    Add Unit
                  </Button>
                </form>
              )}

              <ul className="divide-y divide-slate-200">
                {units.map((unit) => (
                  <li
                    key={unit.id}
                    className="flex items-center justify-between gap-2 py-2.5 text-sm"
                  >
                    {editingUnitId === unit.id ? (
                      <div className="flex flex-1 items-center gap-2">
                        <input
                          aria-label="Edit unit name"
                          value={editUnitName}
                          onChange={(e) => setEditUnitName(e.target.value)}
                          className="flex-1 rounded border border-slate-300 px-2 py-1 text-sm"
                        />
                        <input
                          aria-label="Edit unit symbol"
                          value={editUnitSymbol}
                          onChange={(e) => setEditUnitSymbol(e.target.value)}
                          className="w-24 rounded border border-slate-300 px-2 py-1 text-sm"
                        />
                        <Button
                          size="sm"
                          onClick={() => void handleSaveUnitEdit(unit.id)}
                        >
                          Save
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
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
                            <span className="ml-2 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] text-amber-800">
                              Archived
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          {canEdit && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                setEditingUnitId(unit.id)
                                setEditUnitName(unit.name)
                                setEditUnitSymbol(unit.symbol)
                              }}
                            >
                              Edit
                            </Button>
                          )}
                          {canArchive && (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => void handleToggleUnitArchive(unit)}
                            >
                              {unit.is_active ? 'Archive' : 'Restore'}
                            </Button>
                          )}
                        </div>
                      </>
                    )}
                  </li>
                ))}
                {units.length === 0 && (
                  <li className="py-4 text-sm text-[#566982]">
                    No units configured yet.
                  </li>
                )}
              </ul>
            </div>
          </div>
        </div>
      )}

      {formOpen && (
        <MaterialFormModal
          initialMaterial={editingMaterial}
          categories={activeCategories}
          units={activeUnits}
          currencyCode={currencyCode}
          canManageCosts={canManageCosts}
          onClose={() => {
            setFormOpen(false)
            setEditingMaterial(null)
          }}
          onSubmit={handleMaterialSubmit}
        />
      )}

      {detailMaterial && (
        <MaterialDetailModal
          material={detailMaterial}
          currencyCode={currencyCode}
          canManageCosts={canManageCosts}
          canEdit={canEdit}
          canArchive={canArchive}
          onClose={() => setDetailMaterial(null)}
          onEdit={(material) => {
            setDetailMaterial(null)
            setEditingMaterial(material)
            setFormOpen(true)
          }}
          onArchive={handleArchiveMaterial}
          onRestore={handleRestoreMaterial}
        />
      )}

      {importOpen && accessToken && (
        <MaterialImportModal
          onDownloadTemplate={() =>
            downloadMaterialTemplate(accessToken, companyId)
          }
          onPreviewFile={(file) =>
            previewMaterialsImport(accessToken, companyId, file)
          }
          onConfirmImport={(payload) =>
            confirmMaterialsImport(accessToken, companyId, payload)
          }
          onClose={() => setImportOpen(false)}
          onImportSuccess={(summary) => {
            setImportOpen(false)
            setPage(1)
            setReloadNonce((v) => v + 1)
            setFeedback({
              type: 'success',
              message: `Imported ${summary.inserted_count} material${summary.inserted_count === 1 ? '' : 's'}${summary.skipped_duplicate_count > 0 ? ` (${summary.skipped_duplicate_count} existing duplicates skipped)` : ''}.`,
            })
          }}
        />
      )}
    </div>
  )
}

export function ProductsPage() {
  const { session } = useAuth()
  const { activeCompanyId, activeCompany, activeMembership, activeRole } =
    useTenant()
  const resolvedCompany = activeCompany ?? activeMembership?.company ?? null

  const canManageCosts = activeRole === 'owner' || activeRole === 'admin'
  const canArchive = activeRole === 'owner' || activeRole === 'admin'
  const canImport = activeRole === 'owner' || activeRole === 'admin'
  const canExport =
    activeRole === 'owner' ||
    activeRole === 'admin' ||
    activeRole === 'estimator'
  const canEdit =
    activeRole === 'owner' ||
    activeRole === 'admin' ||
    activeRole === 'estimator'
  const isViewer = activeRole === 'viewer'

  return (
    <DashboardLayout>
      {activeCompanyId && resolvedCompany ? (
        <ProductsWorkspace
          key={activeCompanyId}
          companyId={activeCompanyId}
          companyName={resolvedCompany.name}
          currencyCode={resolvedCompany.currency_code}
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
