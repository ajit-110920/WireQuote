import { useEffect, useState } from 'react'
import { CustomerDetailModal } from '@/components/customers/CustomerDetailModal'
import { CustomerFormModal } from '@/components/customers/CustomerFormModal'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  ApiError,
  archiveCustomer,
  createCustomer,
  fetchCustomers,
  restoreCustomer,
  updateCustomer,
} from '@/lib/api'
import type {
  CustomerCreatePayload,
  CustomerResponse,
  CustomerSortField,
  CustomerStatusFilter,
  CustomerType,
  SortDirection,
} from '@/types/customer'

const PAGE_SIZE = 10

type SortOption = `${CustomerSortField}:${SortDirection}`

function formatCustomerLocation(customer: CustomerResponse): string {
  const parts = [customer.city, customer.state, customer.country].filter(
    (part): part is string => Boolean(part && part.trim()),
  )
  return parts.length > 0 ? parts.join(', ') : '—'
}

interface CustomersWorkspaceProps {
  companyId: string
  companyName: string
  accessToken: string | null
  canEdit: boolean
  canArchive: boolean
  isViewer: boolean
}

function CustomersWorkspace({
  companyId,
  companyName,
  accessToken,
  canEdit,
  canArchive,
  isViewer,
}: CustomersWorkspaceProps) {
  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<CustomerStatusFilter>('active')
  const [typeFilter, setTypeFilter] = useState<'' | CustomerType>('')
  const [sortOption, setSortOption] = useState<SortOption>('created_at:desc')
  const [page, setPage] = useState(1)
  const [reloadNonce, setReloadNonce] = useState(0)

  const requestKey = `${companyId}|${page}|${debouncedSearch}|${statusFilter}|${typeFilter}|${sortOption}|${reloadNonce}`
  const [fetchState, setFetchState] = useState<{
    key: string
    customers: CustomerResponse[]
    total: number
    totalPages: number
    error: string | null
  }>({
    key: '',
    customers: [],
    total: 0,
    totalPages: 0,
    error: null,
  })

  const [feedback, setFeedback] = useState<{
    type: 'success' | 'error'
    message: string
  } | null>(null)

  const [formOpen, setFormOpen] = useState(false)
  const [editingCustomer, setEditingCustomer] =
    useState<CustomerResponse | null>(null)
  const [detailCustomer, setDetailCustomer] = useState<CustomerResponse | null>(
    null,
  )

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
    const [sortBy, sortDir] = sortOption.split(':') as [
      CustomerSortField,
      SortDirection,
    ]

    fetchCustomers(
      accessToken,
      companyId,
      {
        page,
        pageSize: PAGE_SIZE,
        search: debouncedSearch || undefined,
        status: statusFilter,
        customerType: typeFilter || undefined,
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
          customers: result.items,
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
            : 'Unable to load customers.'
        setFetchState({
          key: requestKey,
          customers: [],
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
    page,
    requestKey,
    sortOption,
    statusFilter,
    typeFilter,
  ])

  const loading = Boolean(accessToken && companyId) && fetchState.key !== requestKey
  const loadError = fetchState.key === requestKey ? fetchState.error : null
  const customers = fetchState.customers
  const total = fetchState.total
  const totalPages = fetchState.totalPages

  const hasSearchOrTypeFilters =
    debouncedSearch.length > 0 || typeFilter !== ''
  const hasActiveFilters =
    hasSearchOrTypeFilters || statusFilter !== 'active'

  const handleOpenCreate = () => {
    setFeedback(null)
    setEditingCustomer(null)
    setFormOpen(true)
  }

  const handleOpenEdit = (customer: CustomerResponse) => {
    setFeedback(null)
    setDetailCustomer(null)
    setEditingCustomer(customer)
    setFormOpen(true)
  }

  const handleFormSubmit = async (payload: CustomerCreatePayload) => {
    if (!accessToken) {
      throw new Error('Your session has expired. Please sign in again.')
    }

    if (editingCustomer) {
      const updated = await updateCustomer(
        accessToken,
        companyId,
        editingCustomer.id,
        payload,
      )
      setFormOpen(false)
      setEditingCustomer(null)
      setFeedback({
        type: 'success',
        message: `Customer "${updated.name}" updated.`,
      })
      setReloadNonce((value) => value + 1)
      return
    }

    const created = await createCustomer(accessToken, companyId, payload)
    setFormOpen(false)
    setPage(1)
    setFeedback({
      type: 'success',
      message: `Customer "${created.name}" added.`,
    })
    setReloadNonce((value) => value + 1)
  }

  const handleArchiveCustomer = async (customer: CustomerResponse) => {
    if (!accessToken) {
      throw new Error('Your session has expired. Please sign in again.')
    }
    const archived = await archiveCustomer(accessToken, companyId, customer.id)
    setDetailCustomer(null)
    setFeedback({
      type: 'success',
      message: `Customer "${archived.name}" archived.`,
    })
    if (customers.length === 1 && page > 1 && statusFilter === 'active') {
      setPage((current) => Math.max(1, current - 1))
    } else {
      setReloadNonce((value) => value + 1)
    }
  }

  const handleRestoreCustomer = async (customer: CustomerResponse) => {
    if (!accessToken) {
      throw new Error('Your session has expired. Please sign in again.')
    }
    const restored = await restoreCustomer(accessToken, companyId, customer.id)
    setDetailCustomer(null)
    setFeedback({
      type: 'success',
      message: `Customer "${restored.name}" restored.`,
    })
    if (customers.length === 1 && page > 1 && statusFilter === 'archived') {
      setPage((current) => Math.max(1, current - 1))
    } else {
      setReloadNonce((value) => value + 1)
    }
  }

  const handleResetFilters = () => {
    setSearchInput('')
    setDebouncedSearch('')
    setStatusFilter('active')
    setTypeFilter('')
    setSortOption('created_at:desc')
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
              Customers
            </h1>
            <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
              {companyName}
            </span>
          </div>
          <p className="mt-1 text-sm text-[#566982]">
            Manage residential homeowners, builders, and commercial clients for{' '}
            {companyName}.
          </p>
        </div>

        {canEdit ? (
          <Button type="button" onClick={handleOpenCreate}>
            Add Customer
          </Button>
        ) : null}
      </div>

      {isViewer ? (
        <Alert variant="info">
          You have read-only viewer access in {companyName}. Contact a company
          owner or admin if you need permission to create or edit customers.
        </Alert>
      ) : null}

      {feedback ? (
        <Alert
          variant={feedback.type === 'success' ? 'success' : 'error'}
        >
          {feedback.message}
        </Alert>
      ) : null}

      <div className="rounded-xl border border-[#DFE6EF] bg-white p-4 shadow-sm">
        <div className="grid gap-3 md:grid-cols-12">
          <div className="md:col-span-5">
            <label htmlFor="customer-search" className="sr-only">
              Search customers
            </label>
            <div className="relative">
              <input
                id="customer-search"
                type="search"
                value={searchInput}
                onChange={(event) => {
                  setSearchInput(event.target.value)
                  setPage(1)
                }}
                placeholder="Search by name, business, email, or phone..."
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] placeholder:text-slate-400 focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
              />
            </div>
          </div>

          <div className="md:col-span-2">
            <label htmlFor="customer-status-filter" className="sr-only">
              Filter by status
            </label>
            <select
              id="customer-status-filter"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value as CustomerStatusFilter)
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
            <label htmlFor="customer-type-filter" className="sr-only">
              Filter by customer type
            </label>
            <select
              id="customer-type-filter"
              value={typeFilter}
              onChange={(event) => {
                setTypeFilter(event.target.value as '' | CustomerType)
                setPage(1)
              }}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
            >
              <option value="">All types</option>
              <option value="individual">Individual</option>
              <option value="business">Business</option>
            </select>
          </div>

          <div className="md:col-span-3">
            <label htmlFor="customer-sort" className="sr-only">
              Sort customers
            </label>
            <select
              id="customer-sort"
              value={sortOption}
              onChange={(event) => {
                setSortOption(event.target.value as SortOption)
                setPage(1)
              }}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
            >
              <option value="created_at:desc">Newest first</option>
              <option value="created_at:asc">Oldest first</option>
              <option value="name:asc">Name (A–Z)</option>
              <option value="name:desc">Name (Z–A)</option>
              <option value="updated_at:desc">Recently updated</option>
            </select>
          </div>
        </div>
      </div>

      {loadError ? (
        <div className="rounded-xl border border-rose-200 bg-white p-6 shadow-sm">
          <Alert variant="error" title="Could not load customers">
            {loadError}
          </Alert>
          <div className="mt-4">
            <Button
              type="button"
              variant="outline"
              onClick={() => setReloadNonce((value) => value + 1)}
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
            Loading customers…
          </p>
        </div>
      ) : customers.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center shadow-sm">
          <h2 className="text-base font-semibold text-[#192943]">
            {hasSearchOrTypeFilters
              ? 'No matching customers'
              : statusFilter === 'archived'
                ? 'No archived customers'
                : 'No customers yet'}
          </h2>
          <p className="mt-1 text-sm text-[#566982]">
            {hasActiveFilters
              ? 'Try adjusting your search term or filter criteria.'
              : 'Add your first customer to start building company client records.'}
          </p>
          <div className="mt-5 flex justify-center gap-3">
            {hasActiveFilters ? (
              <Button
                type="button"
                variant="outline"
                onClick={handleResetFilters}
              >
                Reset Filters
              </Button>
            ) : null}
            {!hasActiveFilters && canEdit ? (
              <Button type="button" onClick={handleOpenCreate}>
                Add Customer
              </Button>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-[#DFE6EF] bg-white shadow-sm">
          <div className="hidden border-b border-[#DFE6EF] bg-[#F5F7FB] px-5 py-3 text-xs font-semibold uppercase tracking-wide text-[#566982] md:grid md:grid-cols-12 md:gap-4">
            <div className="md:col-span-4">Customer</div>
            <div className="md:col-span-3">Contact</div>
            <div className="md:col-span-2">Location</div>
            <div className="md:col-span-1">Status</div>
            <div className="text-right md:col-span-2">Actions</div>
          </div>

          <ul className="divide-y divide-slate-200">
            {customers.map((customer) => {
              const dupKey = customer.name.trim().toLowerCase()
              const isDuplicateName =
                customers.filter((c) => c.name.trim().toLowerCase() === dupKey)
                  .length > 1
              return (
              <li
                key={customer.id}
                className="grid grid-cols-1 gap-3 px-5 py-4 transition-colors hover:bg-[#F5F7FB]/70 md:grid-cols-12 md:items-center md:gap-4"
              >
                <div className="md:col-span-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setDetailCustomer(customer)}
                      className="text-left text-sm font-semibold text-[#192943] hover:text-amber-700"
                    >
                      {customer.name}
                    </button>
                    <span className="inline-flex items-center rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium capitalize text-slate-700">
                      {customer.customer_type}
                    </span>
                    {isDuplicateName && (
                      <span
                        title={`Duplicate display name — reference ID ${customer.id}`}
                        className="inline-flex items-center rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-amber-800"
                      >
                        #{customer.id.slice(0, 6)}
                      </span>
                    )}
                  </div>
                  {customer.business_name ? (
                    <p className="mt-0.5 text-xs text-[#566982]">
                      {customer.business_name}
                    </p>
                  ) : null}
                </div>

                <div className="text-sm text-slate-700 md:col-span-3">
                  <p className="truncate">{customer.email ?? '—'}</p>
                  <p className="text-xs text-[#566982]">
                    {customer.phone ?? 'No phone'}
                  </p>
                </div>

                <div className="text-xs text-[#566982] md:col-span-2">
                  {formatCustomerLocation(customer)}
                </div>

                <div className="md:col-span-1">
                  <span
                    className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${
                      customer.is_active
                        ? 'bg-emerald-50 text-emerald-700'
                        : 'bg-slate-100 text-[#566982]'
                    }`}
                  >
                    {customer.is_active ? 'Active' : 'Archived'}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2 md:col-span-2 md:justify-end">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setDetailCustomer(customer)}
                  >
                    View
                  </Button>
                  {canEdit ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => handleOpenEdit(customer)}
                    >
                      Edit
                    </Button>
                  ) : null}
                </div>
              </li>
              )
            })}
          </ul>

          <div className="flex flex-col gap-3 border-t border-[#DFE6EF] bg-[#F5F7FB] px-5 py-3 text-xs text-[#566982] sm:flex-row sm:items-center sm:justify-between">
            <span>
              Showing {startItem}–{endItem} of {total} customer
              {total === 1 ? '' : 's'}
            </span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={page <= 1}
                onClick={() => setPage((current) => Math.max(1, current - 1))}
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
                onClick={() => setPage((current) => current + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </div>
      )}

      {formOpen ? (
        <CustomerFormModal
          initialCustomer={editingCustomer}
          onClose={() => {
            setFormOpen(false)
            setEditingCustomer(null)
          }}
          onSubmit={handleFormSubmit}
        />
      ) : null}

      {detailCustomer ? (
        <CustomerDetailModal
          customer={detailCustomer}
          canEdit={canEdit}
          canArchive={canArchive}
          onClose={() => setDetailCustomer(null)}
          onEdit={handleOpenEdit}
          onArchive={handleArchiveCustomer}
          onRestore={handleRestoreCustomer}
        />
      ) : null}
    </div>
  )
}

export function CustomersPage() {
  const { session } = useAuth()
  const { activeCompanyId, activeCompany, activeMembership, activeRole } =
    useTenant()
  const resolvedCompany = activeCompany ?? activeMembership?.company ?? null

  const canEdit =
    activeRole === 'owner' ||
    activeRole === 'admin' ||
    activeRole === 'estimator'
  const canArchive = activeRole === 'owner' || activeRole === 'admin'
  const isViewer = activeRole === 'viewer'

  return (
    <DashboardLayout>
      {activeCompanyId && resolvedCompany ? (
        <CustomersWorkspace
          key={activeCompanyId}
          companyId={activeCompanyId}
          companyName={resolvedCompany.name}
          accessToken={session?.access_token ?? null}
          canEdit={canEdit}
          canArchive={canArchive}
          isViewer={isViewer}
        />
      ) : null}
    </DashboardLayout>
  )
}
