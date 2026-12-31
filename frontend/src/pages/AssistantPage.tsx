import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AssistantProposalCard } from '@/components/assistant/AssistantProposalCard'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  ApiError,
  createAssistantConversation,
  deleteAssistantConversation,
  fetchAssistantConversationDetail,
  fetchAssistantConversations,
  fetchAssistantSuggestedPrompts,
  fetchQuotationDetail,
  resolveAssistantProposal,
  sendAssistantMessage,
  updateAssistantConversation,
} from '@/lib/api'
import type {
  AssistantConversationResponse,
  AssistantMessageResponse,
  AssistantProposalResponse,
  PreferredLanguage,
} from '@/types/assistant'
import type { QuotationDetailResponse } from '@/types/quotation'

function makeUuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16)
  })
}

function formatTime(iso?: string | null): string {
  if (!iso) return ''
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  return dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export function AssistantPage() {
  const { session } = useAuth()
  const { activeCompanyId, activeCompany, activeRole } = useTenant()
  const [searchParams] = useSearchParams()
  const initialQuotationId = searchParams.get('quotationId') || null

  const accessToken = session?.access_token ?? ''
  const canEdit = activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'

  return (
    <DashboardLayout>
      {activeCompanyId ? (
        <AssistantWorkspace
          key={`${activeCompanyId}-${initialQuotationId ?? 'none'}`}
          accessToken={accessToken}
          companyId={activeCompanyId}
          companyName={activeCompany?.name ?? 'Workspace'}
          canEdit={canEdit}
          initialQuotationId={initialQuotationId}
        />
      ) : (
        <div className="p-6 text-sm text-[#566982]">Select a company to open the assistant.</div>
      )}
    </DashboardLayout>
  )
}

function AssistantWorkspace({
  accessToken,
  companyId,
  companyName,
  canEdit,
  initialQuotationId,
}: {
  accessToken: string
  companyId: string
  companyName: string
  canEdit: boolean
  initialQuotationId: string | null
}) {
  const [conversations, setConversations] = useState<AssistantConversationResponse[]>([])
  const [activeConvId, setActiveConvId] = useState<string | null>(null)
  const [messages, setMessages] = useState<AssistantMessageResponse[]>([])
  const [pendingProposal, setPendingProposal] = useState<AssistantProposalResponse | null>(null)
  const [suggestedPrompts, setSuggestedPrompts] = useState<string[]>([])
  const [quotationPreviewState, setQuotationPreviewState] = useState<{
    key: string
    detail: QuotationDetailResponse | null
    errorKind: 'not_found' | 'forbidden' | 'error' | null
    errorMessage: string | null
  } | null>(null)
  const [language, setLanguage] = useState<PreferredLanguage>('auto')
  const [draft, setDraft] = useState('')
  const [loadingList, setLoadingList] = useState(true)
  const [sending, setSending] = useState(false)
  const [creatingConv, setCreatingConv] = useState(false)
  const [resolving, setResolving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [failedRetry, setFailedRetry] = useState<{ text: string; clientMessageId: string } | null>(null)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const abortRef = useRef<AbortController | null>(null)
  const messagesEndRef = useRef<HTMLDivElement | null>(null)
  const skipDetailFetchForRef = useRef<string | null>(null)

  const activeConv = useMemo(
    () => conversations.find((c) => c.id === activeConvId) ?? null,
    [conversations, activeConvId],
  )
  const effectiveQuotationId = activeConv?.active_quotation_id ?? initialQuotationId

  useEffect(() => {
    const controller = new AbortController()
    void fetchAssistantConversations(accessToken, companyId, 1, 20, controller.signal)
      .then((res) => {
        setConversations(res.items)
        setActiveConvId((prev) => {
          if (prev || res.items.length === 0) return prev
          if (initialQuotationId) {
            const linked = res.items.find((c) => c.active_quotation_id === initialQuotationId)
            return linked ? linked.id : prev
          }
          return res.items[0].id
        })
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof ApiError ? err.message : 'Unable to load conversations.')
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoadingList(false)
        }
      })
    return () => controller.abort()
  }, [accessToken, companyId, initialQuotationId])

  useEffect(() => {
    const controller = new AbortController()
    void fetchAssistantSuggestedPrompts(
      accessToken,
      companyId,
      Boolean(effectiveQuotationId),
      controller.signal,
    )
      .then((res) => setSuggestedPrompts(res.prompts))
      .catch(() => {})
    return () => controller.abort()
  }, [accessToken, companyId, effectiveQuotationId])

  const activeQuoteLoadKey = effectiveQuotationId ? `${companyId}:${effectiveQuotationId}` : ''
  const matchesActiveQuoteKey =
    Boolean(activeQuoteLoadKey) && quotationPreviewState?.key === activeQuoteLoadKey
  const quoteLoading = Boolean(activeQuoteLoadKey) && !matchesActiveQuoteKey
  const quotationPreview = matchesActiveQuoteKey ? (quotationPreviewState?.detail ?? null) : null
  const quoteLoadError = matchesActiveQuoteKey ? (quotationPreviewState?.errorKind ?? null) : null
  const quoteLoadMessage = matchesActiveQuoteKey ? (quotationPreviewState?.errorMessage ?? null) : null

  useEffect(() => {
    if (!effectiveQuotationId) return
    const controller = new AbortController()
    const targetKey = `${companyId}:${effectiveQuotationId}`
    void fetchQuotationDetail(accessToken, companyId, effectiveQuotationId, controller.signal)
      .then((q) => {
        if (controller.signal.aborted) return
        setQuotationPreviewState({
          key: targetKey,
          detail: q,
          errorKind: null,
          errorMessage: null,
        })
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (err instanceof ApiError && err.status === 404) {
          setQuotationPreviewState({
            key: targetKey,
            detail: null,
            errorKind: 'not_found',
            errorMessage: 'Linked quotation could not be found in this company.',
          })
        } else if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          setQuotationPreviewState({
            key: targetKey,
            detail: null,
            errorKind: 'forbidden',
            errorMessage: 'You do not have permission to view this linked quotation.',
          })
        } else {
          setQuotationPreviewState({
            key: targetKey,
            detail: null,
            errorKind: 'error',
            errorMessage:
              err instanceof ApiError ? err.message : 'Unable to load linked quotation details.',
          })
        }
      })
    return () => controller.abort()
  }, [accessToken, companyId, effectiveQuotationId])

  useEffect(() => {
    if (!activeConvId) return
    if (skipDetailFetchForRef.current === activeConvId) {
      skipDetailFetchForRef.current = null
      return
    }
    const controller = new AbortController()
    void fetchAssistantConversationDetail(accessToken, companyId, activeConvId, controller.signal)
      .then((detail) => {
        setMessages(detail.messages)
        setPendingProposal(detail.pending_proposal ?? null)
        setLanguage(detail.conversation.preferred_language)
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof ApiError ? err.message : 'Failed to load conversation history.')
      })
    return () => controller.abort()
  }, [accessToken, companyId, activeConvId])

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length])

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  const handleNewConversation = async (): Promise<string | null> => {
    setError(null)
    setCreatingConv(true)
    try {
      const created = await createAssistantConversation(accessToken, companyId, {
        title: initialQuotationId ? 'Quotation Assistant' : 'New Conversation',
        preferred_language: language,
        active_quotation_id: initialQuotationId,
      })
      setConversations((prev) => [created, ...prev])
      skipDetailFetchForRef.current = created.id
      setActiveConvId(created.id)
      setMessages([])
      setPendingProposal(null)
      setFailedRetry(null)
      return created.id
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create conversation.')
      return null
    } finally {
      setCreatingConv(false)
    }
  }

  const handleRenameSubmit = async (convId: string) => {
    const trimmed = renameValue.trim()
    if (!trimmed) return
    try {
      const updated = await updateAssistantConversation(accessToken, companyId, convId, {
        title: trimmed,
      })
      setConversations((prev) => prev.map((c) => (c.id === convId ? updated : c)))
      setRenamingId(null)
      setRenameValue('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Rename failed.')
    }
  }

  const handleDelete = async (convId: string) => {
    try {
      await deleteAssistantConversation(accessToken, companyId, convId)
      setConversations((prev) => prev.filter((c) => c.id !== convId))
      if (activeConvId === convId) {
        setActiveConvId(null)
        setMessages([])
        setPendingProposal(null)
      }
      setNotice('Conversation deleted.')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Delete failed.')
    }
  }

  const sendText = async (rawText: string, retryId?: string) => {
    const text = rawText.trim()
    if (!text || sending) return
    setError(null)
    setNotice(null)
    setFailedRetry(null)

    let convId = activeConvId
    if (!convId) {
      convId = await handleNewConversation()
      if (!convId) return
    }

    const clientMessageId = retryId ?? makeUuid()
    const controller = new AbortController()
    abortRef.current = controller
    setSending(true)
    if (!retryId) setDraft('')

    try {
      const turn = await sendAssistantMessage(
        accessToken,
        companyId,
        convId,
        {
          message: text,
          preferred_language: language,
          active_quotation_id: effectiveQuotationId,
          client_message_id: clientMessageId,
        },
        controller.signal,
      )
      setMessages((prev) => [...prev, turn.user_message, turn.assistant_message])
      setPendingProposal(turn.proposal ?? null)
      setConversations((prev) =>
        prev.map((c) =>
          c.id === convId
            ? { ...c, message_count: c.message_count + (turn.replayed ? 0 : 2) }
            : c,
        ),
      )
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        setNotice('Generation cancelled.')
      } else {
        setError(err instanceof ApiError ? err.message : 'Failed to send message.')
        setFailedRetry({ text, clientMessageId })
      }
    } finally {
      setSending(false)
      abortRef.current = null
    }
  }

  const handleResolveProposal = async (action: 'accept' | 'reject' | 'undo' | 'redo') => {
    if (!pendingProposal || resolving) return
    setResolving(true)
    setError(null)
    setNotice(null)
    try {
      const res = await resolveAssistantProposal(accessToken, companyId, pendingProposal.id, {
        action,
        client_action_id: makeUuid(),
        expected_quotation_version: pendingProposal.expected_quotation_version ?? null,
      })
      setPendingProposal((prev) =>
        prev
          ? {
              ...prev,
              status: res.proposal_status,
              applied_quotation_version:
                res.applied_quotation_version ?? prev.applied_quotation_version,
            }
          : null,
      )
      if (res.saved_to_database && effectiveQuotationId) {
        const targetKey = `${companyId}:${effectiveQuotationId}`
        void fetchQuotationDetail(accessToken, companyId, effectiveQuotationId)
          .then((q) =>
            setQuotationPreviewState({
              key: targetKey,
              detail: q,
              errorKind: null,
              errorMessage: null,
            }),
          )
          .catch(() => {})
      }
      setNotice(
        res.warnings.length > 0 ? `${res.message} ${res.warnings.join(' ')}` : res.message,
      )
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Proposal action failed.')
    } finally {
      setResolving(false)
    }
  }

  const handleCopy = async (content: string) => {
    try {
      await navigator.clipboard.writeText(content)
      setNotice('Response copied to clipboard.')
    } catch {
      setError('Clipboard copy is unavailable in this browser.')
    }
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault()
      void sendText(draft)
    }
  }

  return (
    <div className="flex flex-col gap-4 lg:flex-row lg:h-[calc(100vh-5rem)]">
      {/* Left Conversation History Sidebar */}
      <aside className="w-full lg:w-64 shrink-0 flex flex-col rounded-xl border border-[#DFE6EF] bg-white overflow-hidden">
        <div className="p-3 border-b border-[#DFE6EF] space-y-2">
          <div className="flex items-center justify-between">
            <h1 className="text-sm font-semibold text-[#192943]">AI Assistant</h1>
            <Button type="button" onClick={() => void handleNewConversation()}>
              New Chat
            </Button>
          </div>
          <p className="text-[11px] text-[#566982] truncate">Company: {companyName}</p>
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-1 max-h-60 lg:max-h-none">
          {loadingList && <p className="p-2 text-xs text-[#566982]">Loading history...</p>}
          {!loadingList && conversations.length === 0 && (
            <p className="p-2 text-xs text-[#566982]">
              No conversations yet. Start asking about quotations, GST, or historical rates.
            </p>
          )}
          {conversations.map((conv) => (
            <div
              key={conv.id}
              className={`rounded-lg p-2 text-xs border transition-colors ${
                conv.id === activeConvId
                  ? 'border-slate-900 bg-[#225BDC] text-white'
                  : 'border-transparent hover:bg-slate-100 text-slate-800'
              }`}
            >
              {renamingId === conv.id ? (
                <div className="flex gap-1">
                  <input
                    aria-label="Rename conversation"
                    value={renameValue}
                    onChange={(e) => setRenameValue(e.target.value)}
                    className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[#192943]"
                  />
                  <button
                    type="button"
                    onClick={() => void handleRenameSubmit(conv.id)}
                    className="px-1.5 font-semibold text-amber-300 cursor-pointer"
                  >
                    Save
                  </button>
                </div>
              ) : (
                <div className="flex items-center justify-between gap-1">
                  <button
                    type="button"
                    onClick={() => setActiveConvId(conv.id)}
                    className="min-w-0 flex-1 text-left truncate font-medium cursor-pointer"
                  >
                    {conv.title}
                  </button>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      aria-label={`Rename ${conv.title}`}
                      onClick={() => {
                        setRenamingId(conv.id)
                        setRenameValue(conv.title)
                      }}
                      className="text-[10px] opacity-80 hover:opacity-100 cursor-pointer"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete ${conv.title}`}
                      onClick={() => void handleDelete(conv.id)}
                      className="text-[10px] text-rose-400 hover:text-rose-300 cursor-pointer"
                    >
                      Del
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      </aside>

      {/* Center Conversation Panel */}
      <section className="flex-1 flex flex-col rounded-xl border border-[#DFE6EF] bg-white overflow-hidden min-h-[500px]">
        <header className="px-4 py-3 border-b border-[#DFE6EF] flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-sm font-semibold text-[#192943]">
              {activeConv?.title ?? 'WireQuote Assistant'}
            </p>
            <p className="text-xs text-[#566982]">
              English · Hindi · Marathi · Hinglish · Roman Marathi
            </p>
          </div>
          <div className="flex items-center gap-2">
            <label htmlFor="assistant-lang" className="text-xs text-[#566982]">
              Language
            </label>
            <select
              id="assistant-lang"
              value={language}
              onChange={(e) => setLanguage(e.target.value as PreferredLanguage)}
              className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-[#192943]"
            >
              <option value="auto">Auto-detect</option>
              <option value="en">English</option>
              <option value="hi">Hindi</option>
              <option value="mr">Marathi</option>
              <option value="hinglish">Hinglish</option>
              <option value="marathi_roman">Roman Marathi</option>
            </select>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {error && <Alert variant="error">{error}</Alert>}
          {notice && <Alert variant="success">{notice}</Alert>}

          {messages.length === 0 && (
            <div className="space-y-3 py-6">
              <p className="text-sm text-[#566982]">
                Ask about your quotation, check historical selling rates, or propose changes with full preview before saving.
              </p>
              <div className="flex flex-wrap gap-2">
                {suggestedPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => void sendText(prompt)}
                    className="rounded-full border border-[#DFE6EF] bg-[#F5F7FB] px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg) => {
            const isUser = msg.role === 'user'
            const refs = msg.structured_payload?.references ?? []
            const clar = msg.structured_payload?.clarification
            return (
              <div
                key={msg.id}
                className={`flex flex-col gap-1.5 ${isUser ? 'items-end' : 'items-start'}`}
              >
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-wrap ${
                    isUser
                      ? 'bg-[#225BDC] text-white'
                      : 'bg-slate-100 text-[#192943] border border-[#DFE6EF]'
                  }`}
                >
                  {msg.content}
                </div>
                <div className="flex items-center gap-2 px-1 text-[11px] text-[#566982]">
                  <span>{formatTime(msg.created_at)}</span>
                  {!isUser && (
                    <>
                      <span>{msg.orchestration_mode}</span>
                      <button
                        type="button"
                        onClick={() => void handleCopy(msg.content)}
                        className="underline hover:text-[#192943] cursor-pointer"
                      >
                        Copy
                      </button>
                    </>
                  )}
                </div>

                {refs.length > 0 && (
                  <div className="max-w-[85%] w-full grid gap-2 sm:grid-cols-2">
                    {refs.map((ref, idx) => (
                      <div
                        key={`${ref.reference}-${idx}`}
                        className="rounded-lg border border-[#DFE6EF] bg-white p-2.5 text-xs space-y-0.5"
                      >
                        <p className="font-semibold text-[#192943] truncate">{ref.item_name}</p>
                        <p className="text-slate-700">
                          {ref.currency_code} {ref.rate} / {ref.unit ?? 'unit'}
                        </p>
                        <p className="text-[#566982] truncate">
                          {ref.reference} {ref.date ? `· ${ref.date}` : ''}
                        </p>
                      </div>
                    ))}
                  </div>
                )}

                {clar && clar.options.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 max-w-[85%]">
                    {clar.options.map((opt) => (
                      <button
                        key={opt}
                        type="button"
                        onClick={() => void sendText(opt)}
                        className="rounded-full border border-amber-300 bg-amber-50 px-2.5 py-1 text-xs text-amber-900 hover:bg-amber-100 cursor-pointer"
                      >
                        {opt}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )
          })}

          {pendingProposal && (
            <AssistantProposalCard
              proposal={pendingProposal}
              canEdit={canEdit}
              busy={resolving}
              onResolve={(action) => void handleResolveProposal(action)}
            />
          )}

          {failedRetry && (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="secondary"
                onClick={() => void sendText(failedRetry.text, failedRetry.clientMessageId)}
              >
                Retry Last Message
              </Button>
            </div>
          )}

          {sending && (
            <p className="text-xs text-[#566982]" role="status">
              Thinking and validating...
            </p>
          )}
          <div ref={messagesEndRef} />
        </div>

        <footer className="border-t border-[#DFE6EF] p-3 space-y-2 bg-[#F5F7FB]">
          <div className="flex gap-2">
            <textarea
              aria-label="Assistant message"
              rows={2}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask in English, Hindi, or Marathi... (Ctrl+Enter to send)"
              className="flex-1 resize-none rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
            />
            <div className="flex flex-col gap-1.5 shrink-0">
              <Button
                type="button"
                disabled={sending || creatingConv || !draft.trim()}
                onClick={() => void sendText(draft)}
              >
                Send
              </Button>
              {sending && (
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => abortRef.current?.abort()}
                >
                  Cancel
                </Button>
              )}
            </div>
          </div>
        </footer>
      </section>

      {/* Right Active Quotation Context Panel (Desktop Split-View) */}
      <aside className="w-full lg:w-72 shrink-0 rounded-xl border border-[#DFE6EF] bg-white p-4 space-y-3 overflow-y-auto">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-[#566982]">
          Active Quotation Context
        </h2>
        {quoteLoading ? (
          <div role="status" className="text-xs text-[#566982] flex items-center gap-2">
            <span className="inline-block h-3.5 w-3.5 rounded-full border-2 border-[#225BDC] border-t-transparent animate-spin" />
            <span>Loading linked quotation context...</span>
          </div>
        ) : quoteLoadError ? (
          <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 space-y-1">
            <p className="font-semibold">
              {quoteLoadError === 'not_found'
                ? 'Linked quotation not found'
                : quoteLoadError === 'forbidden'
                  ? 'Linked quotation inaccessible'
                  : 'Unable to load linked quotation'}
            </p>
            <p>{quoteLoadMessage}</p>
          </div>
        ) : quotationPreview ? (
          <div className="space-y-3 text-xs">
            <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-3 space-y-1">
              <p className="font-semibold text-[#192943]">
                {quotationPreview.quotation_number}
              </p>
              <p className="text-[#566982]">{quotationPreview.title}</p>
              <p className="capitalize text-[#566982]">
                Status: {quotationPreview.status} · v{quotationPreview.version}
              </p>
              <p className="font-semibold text-[#192943] pt-1">
                {quotationPreview.currency_code} {quotationPreview.grand_total}
              </p>
            </div>
            <div className="space-y-1">
              <p className="font-semibold text-slate-700">
                Line Items ({quotationPreview.items.length})
              </p>
              <ul className="divide-y divide-slate-100 max-h-60 overflow-y-auto">
                {quotationPreview.items.map((it, idx) => (
                  <li key={it.id ?? idx} className="py-1.5 flex justify-between gap-2">
                    <span className="truncate text-slate-800">
                      {idx + 1}. {it.name}
                    </span>
                    <span className="shrink-0 text-[#566982]">
                      {it.quantity} {it.unit_symbol}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
            <Link
              to={`/quotations/${quotationPreview.id}`}
              className="inline-flex w-full items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-[#F5F7FB]"
            >
              Open in Quotation Editor
            </Link>
          </div>
        ) : (
          <p className="text-xs text-[#566982]">
            No quotation linked. Open the assistant from any quotation editor to review live totals, items, and change previews side-by-side.
          </p>
        )}
      </aside>
    </div>
  )
}
