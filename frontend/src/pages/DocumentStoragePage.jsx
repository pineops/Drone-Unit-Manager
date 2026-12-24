import { useState, useEffect, useCallback } from 'react'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { ownsDocument } from '@/lib/ownership'
import {
  FolderOpen, FolderPlus, FileText, ChevronRight, ChevronDown,
  Trash2, Edit2, X, File, Search, Home,
  FileImage, FileSpreadsheet, Save, FolderInput, Upload, Lock, History
} from 'lucide-react'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import DocumentUploadForm from '@/components/DocumentUploadForm'
import { RecentlyDeletedModal } from '@/components/RecentlyDeletedModal'
import { ReleaseHoldDialog } from '@/components/ReleaseHoldDialog'

export default function DocumentStoragePage() {
  const [folders, setFolders] = useState([])
  const [selectedFolder, setSelectedFolder] = useState(null)
  const [documents, setDocuments] = useState([])
  const [allDocuments, setAllDocuments] = useState([])
  const [loading, setLoading] = useState(true)
  const [docsLoading, setDocsLoading] = useState(false)
  const [showCreateFolder, setShowCreateFolder] = useState(false)
  const [newFolderName, setNewFolderName] = useState('')
  const [newFolderParent, setNewFolderParent] = useState(null)
  const [editingFolder, setEditingFolder] = useState(null)
  const [editName, setEditName] = useState('')
  const [editingDoc, setEditingDoc] = useState(null)
  const [editDocTitle, setEditDocTitle] = useState('')
  const [movingDoc, setMovingDoc] = useState(null)
  const [expandedFolders, setExpandedFolders] = useState(new Set())
  const [search, setSearch] = useState('')
  const [showUpload, setShowUpload] = useState(false)
  const [confirmDeleteFolder, setConfirmDeleteFolder] = useState(null)
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState(null)
  const [showDeleted, setShowDeleted] = useState(false)
  const { user, can, canRecord, isAdmin } = useAuth()
  // The held document an admin is releasing, while the reason dialog is open.
  const [releasing, setReleasing] = useState(null)
  const canUpload = can('files.upload')
  const canManageFolders = can('folders.manage')
  const canCustody = can('files.custody')
  const toast = useToast()

  const loadFolders = useCallback(async () => {
    try {
      const f = await api.get('/folders')
      setFolders(f)
      // Expand all folders by default
      setExpandedFolders(new Set(f.map(folder => folder.id)))
    } catch (err) {
      toast.error(err.message || 'An error occurred')
    }
  }, [toast])

  const loadDocuments = useCallback(async (folderId) => {
    setDocsLoading(true)
    try {
      if (folderId) {
        const docs = await api.get(`/folders/${folderId}/documents`)
        setDocuments(docs)
      } else {
        setDocuments([])
      }
    } catch (err) {
      toast.error(err.message || 'An error occurred')
    } finally {
      setDocsLoading(false)
    }
  }, [toast])

  const loadAllDocuments = useCallback(async () => {
    try {
      const docs = await api.get('/documents')
      setAllDocuments(Array.isArray(docs) ? docs : [])
    } catch {
      setAllDocuments([])
    }
  }, [])

  // Focus a freshly revealed inline input on mount. Replaces the browser
  // autofocus attribute (which the accessibility linter flags) with an
  // equivalent that only fires on mount, so it never steals focus on a
  // re-render; the callback is stable, so React calls it only when the input
  // mounts or unmounts.
  const focusOnMount = useCallback((el) => { el?.focus() }, [])

  useEffect(() => {
    void Promise.all([loadFolders(), loadAllDocuments()]).finally(() => setLoading(false))
  }, [loadFolders, loadAllDocuments])

  useEffect(() => {
    const controller = new AbortController()

    if (selectedFolder === 'unfiled') {
      // Show documents without a folder
      setDocsLoading(true)
      api.get('/documents').then(docs => {
        if (!controller.signal.aborted) {
          const unfiled = (Array.isArray(docs) ? docs : []).filter(d => !d.folder_id)
          setDocuments(unfiled)
        }
      }).catch(err => {
        if (!controller.signal.aborted) toast.error(err.message || 'An error occurred')
      }).finally(() => {
        if (!controller.signal.aborted) setDocsLoading(false)
      })
    } else if (selectedFolder) {
      loadDocuments(selectedFolder)
    } else {
      setDocuments([])
    }

    return () => controller.abort()
  }, [selectedFolder, loadDocuments, toast])

  // Build folder tree
  const buildTree = (parentId = null) => {
    return folders
      .filter(f => f.parent_id === parentId)
      .sort((a, b) => a.name.localeCompare(b.name))
  }

  const toggleExpand = (id) => {
    setExpandedFolders(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const getBreadcrumbs = () => {
    if (!selectedFolder) return []
    const crumbs = []
    let current = folders.find(f => f.id === selectedFolder)
    while (current) {
      crumbs.unshift(current)
      current = current.parent_id ? folders.find(f => f.id === current.parent_id) : null
    }
    return crumbs
  }

  const handleCreateFolder = async () => {
    if (!newFolderName.trim()) return
    try {
      await api.post('/folders', { name: newFolderName.trim(), parent_id: newFolderParent })
      setNewFolderName('')
      setShowCreateFolder(false)
      setNewFolderParent(null)
      loadFolders()
    } catch (err) {
      toast.error(err.message || 'An error occurred')
    }
  }

  const handleRenameFolder = async () => {
    if (!editName.trim() || !editingFolder) return
    try {
      await api.patch(`/folders/${editingFolder}`, { name: editName.trim() })
      setEditingFolder(null)
      setEditName('')
      loadFolders()
    } catch (err) {
      toast.error(err.message || 'An error occurred')
    }
  }

  const handleDeleteFolder = async (id) => {
    try {
      await api.delete(`/folders/${id}`)
      if (selectedFolder === id) setSelectedFolder(null)
      loadFolders()
      // Its documents are now unfiled, so the Unfiled count changes too.
      loadAllDocuments()
    } catch (err) {
      toast.error(err.message || 'An error occurred')
    }
  }

  const refreshAfterUpload = async () => {
    setShowUpload(false)
    loadFolders()
    loadAllDocuments()
    if (selectedFolder === 'unfiled') {
      const docs = await api.get('/documents').catch(() => [])
      setDocuments((Array.isArray(docs) ? docs : []).filter(d => !d.folder_id))
    } else if (selectedFolder) {
      loadDocuments(selectedFolder)
    }
  }

  const handleMoveDocument = async (docId, folderId) => {
    try {
      await api.patch(`/documents/${docId}`, { folder_id: folderId })
      setMovingDoc(null)
      if (selectedFolder === 'unfiled') {
        const docs = await api.get('/documents')
        setDocuments((Array.isArray(docs) ? docs : []).filter(d => !d.folder_id))
      } else {
        loadDocuments(selectedFolder)
      }
      loadFolders()
      loadAllDocuments()
    } catch (err) {
      toast.error(err.message || 'An error occurred')
    }
  }

  const handleRenameDocument = async (docId) => {
    if (!editDocTitle.trim()) return
    try {
      await api.patch(`/documents/${docId}`, { title: editDocTitle.trim() })
      setEditingDoc(null)
      setEditDocTitle('')
      if (selectedFolder === 'unfiled') {
        const docs = await api.get('/documents')
        setDocuments((Array.isArray(docs) ? docs : []).filter(d => !d.folder_id))
      } else {
        loadDocuments(selectedFolder)
      }
      loadAllDocuments()
    } catch (err) {
      toast.error(err.message || 'An error occurred')
    }
  }

  const handleDeleteDocument = async (doc) => {
    try {
      await api.delete(`/documents/${doc.id}`)
      setDocuments(prev => prev.filter(d => d.id !== doc.id))
      loadFolders()
      loadAllDocuments()
    } catch (err) {
      toast.error(err.message || 'Could not delete the document')
    }
  }

  const setHeld = (id, held) => setDocuments(prev => prev.map(d => (d.id === id ? { ...d, legal_hold: held } : d)))

  // Placing a hold is one click. Releasing one asks an admin for a reason.
  const toggleHold = async (doc) => {
    if (doc.legal_hold) {
      setReleasing(doc)
      return
    }
    try {
      await api.put(`/documents/${doc.id}/hold`, { legal_hold: true })
      setHeld(doc.id, true)
    } catch (err) {
      toast.error(err.message || 'Could not change the legal hold')
    }
  }

  const releaseHold = async (reason) => {
    await api.put(`/documents/${releasing.id}/hold`, { legal_hold: false, reason })
    setHeld(releasing.id, false)
  }

  const refreshAfterRestore = () => {
    loadFolders()
    loadAllDocuments()
    if (selectedFolder && selectedFolder !== 'unfiled') loadDocuments(selectedFolder)
  }

  const formatSize = (bytes) => {
    if (!bytes) return ''
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`
    return `${(bytes / 1048576).toFixed(1)} MB`
  }

  const formatDate = (iso) => {
    if (!iso) return ''
    return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
  }

  const getFileIcon = (mime) => {
    if (!mime) return <File className="w-5 h-5 text-muted-foreground" />
    if (mime.includes('pdf')) return <FileText className="w-5 h-5 text-danger" />
    if (mime.includes('image')) return <FileImage className="w-5 h-5 text-info" />
    if (mime.includes('spreadsheet') || mime.includes('excel')) return <FileSpreadsheet className="w-5 h-5 text-success" />
    return <FileText className="w-5 h-5 text-muted-foreground" />
  }

  // Documents displayed - either from selected folder or unfiled search results
  const displayDocs = selectedFolder ? documents : []
  const filteredDocs = search
    ? displayDocs.filter(d => (d.title || d.filename || '').toLowerCase().includes(search.toLowerCase()))
    : displayDocs

  // Count unfiled documents
  const unfiledCount = allDocuments.filter(d => !d.folder_id).length

  if (loading) {
    return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>
  }

  const renderFolderNode = (folder, depth = 0) => {
    const children = buildTree(folder.id)
    const hasChildren = children.length > 0
    const isExpanded = expandedFolders.has(folder.id)
    const isSelected = selectedFolder === folder.id

    return (
      <div key={folder.id} role="none">
        <div
          role="treeitem"
          aria-selected={isSelected}
          aria-expanded={hasChildren ? isExpanded : undefined}
          className={`flex items-center gap-1.5 px-2 py-1.5 rounded-lg cursor-pointer group transition-colors ${
            isSelected ? 'bg-primary/15 text-primary' : 'text-foreground hover:bg-muted/50'
          }`}
          style={{ paddingLeft: `${depth * 16 + 8}px` }}
          tabIndex={0}
          onClick={() => {
            setSelectedFolder(folder.id)
            if (hasChildren) toggleExpand(folder.id)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelectedFolder(folder.id); if (hasChildren) { toggleExpand(folder.id) } }
          }}
        >
          {hasChildren ? (
            <button aria-label={`${isExpanded ? 'Collapse' : 'Expand'} ${folder.name}`} aria-expanded={isExpanded}
              onClick={(e) => { e.stopPropagation(); toggleExpand(folder.id) }}
              className="min-h-6 min-w-6 inline-flex items-center justify-center p-0.5 shrink-0"
            >
              {isExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
            </button>
          ) : (
            <span className="w-4.5 shrink-0" />
          )}
          <FolderOpen className={`w-4 h-4 shrink-0 ${isSelected ? 'text-primary' : 'text-warning'}`} />
          <span className="text-sm truncate flex-1">{folder.name}</span>
          <span className="text-xs text-muted-foreground shrink-0">{folder.document_count}</span>
          {canManageFolders && !folder.is_system && (
            <div className="hidden group-hover:flex items-center gap-0.5 shrink-0">
              <button
                onClick={(e) => { e.stopPropagation(); setEditingFolder(folder.id); setEditName(folder.name) }}
                className="min-h-6 min-w-6 inline-flex items-center justify-center p-0.5 text-muted-foreground hover:text-primary"
                aria-label="Edit"
              >
                <Edit2 className="w-3 h-3" />
              </button>
              <button
                onClick={(e) => { e.stopPropagation(); setConfirmDeleteFolder(folder.id) }}
                className="min-h-6 min-w-6 inline-flex items-center justify-center p-0.5 text-muted-foreground hover:text-destructive"
                aria-label="Delete folder"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </div>
          )}
        </div>
        {hasChildren && isExpanded && (
          <div role="group">
            {children.map(child => renderFolderNode(child, depth + 1))}
          </div>
        )}
      </div>
    )
  }

  const selectedFolderObj = folders.find(f => f.id === selectedFolder)

  return (
    <div className="flex gap-4 h-[calc(100vh-8rem)]">
      {/* Sidebar - Folder Tree */}
      <div className="w-64 shrink-0 bg-card border border-border rounded-xl flex flex-col overflow-hidden">
        <div className="flex items-center justify-between p-3 border-b border-border">
          <h2 className="text-sm font-semibold text-foreground">Folders</h2>
          {canManageFolders && (
            <button
              onClick={() => { setShowCreateFolder(true); setNewFolderParent(selectedFolder) }}
              className="p-1 text-muted-foreground hover:text-primary transition-colors"
              title="New Folder"
            >
              <FolderPlus className="w-4 h-4" />
            </button>
          )}
        </div>
        <div className="flex-1 overflow-y-auto p-2 space-y-0.5" role="tree" aria-label="Document folders">
          {buildTree(null).map(f => renderFolderNode(f))}

          {/* Unfiled section */}
          <div
            role="treeitem"
            aria-selected={selectedFolder === 'unfiled'}
            className={`flex items-center gap-1.5 px-2 py-1.5 rounded-lg cursor-pointer mt-2 border-t border-border pt-3 transition-colors ${
              selectedFolder === 'unfiled' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:bg-muted/50'
            }`}
            tabIndex={0}
            onClick={() => setSelectedFolder('unfiled')}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelectedFolder('unfiled') } }}
          >
            <span className="w-4.5 shrink-0" />
            <FileText className="w-4 h-4 shrink-0" />
            <span className="text-sm flex-1">Unfiled</span>
            <span className="text-xs">{unfiledCount}</span>
          </div>
        </div>

        {/* Create folder inline */}
        {showCreateFolder && (
          <div className="p-3 border-t border-border space-y-2">
            <input aria-label="Folder name"
              ref={focusOnMount}
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') { void handleCreateFolder() } if (e.key === 'Escape') { setShowCreateFolder(false) } }}
              placeholder="Folder name"
              className="w-full px-2 py-1.5 bg-secondary border border-border rounded-lg text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            />
            <div className="flex gap-1">
              <button
                onClick={handleCreateFolder}
                className="flex-1 px-2 py-1 bg-primary text-primary-foreground rounded text-xs font-medium"
              >
                Create
              </button>
              <button
                onClick={() => setShowCreateFolder(false)}
                className="flex-1 px-2 py-1 bg-muted text-muted-foreground rounded text-xs"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {/* Rename folder inline */}
        {editingFolder && (
          <div className="p-3 border-t border-border space-y-2">
            <p className="text-xs text-muted-foreground">Rename folder</p>
            <input aria-label="Folder name"
              ref={focusOnMount}
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') { void handleRenameFolder() } if (e.key === 'Escape') { setEditingFolder(null) } }}
              className="w-full px-2 py-1.5 bg-secondary border border-border rounded-lg text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            />
            <div className="flex gap-1">
              <button onClick={handleRenameFolder} className="flex-1 px-2 py-1 bg-primary text-primary-foreground rounded text-xs font-medium">
                Save
              </button>
              <button onClick={() => setEditingFolder(null)} className="flex-1 px-2 py-1 bg-muted text-muted-foreground rounded text-xs">
                Cancel
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Main Content */}
      <div className="flex-1 bg-card border border-border rounded-xl flex flex-col overflow-hidden">
        {/* Breadcrumb + Search */}
        <div className="flex items-center justify-between p-3 border-b border-border gap-4">
          <div className="flex items-center gap-1.5 text-sm min-w-0">
            <button
              onClick={() => setSelectedFolder(null)}
              className="text-muted-foreground hover:text-foreground transition-colors shrink-0"
              aria-label="All folders"
              title="All folders"
            >
              <Home className="w-4 h-4" />
            </button>
            {getBreadcrumbs().map((crumb, i) => (
              <div key={crumb.id} className="flex items-center gap-1.5 min-w-0">
                <ChevronRight className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                <button
                  onClick={() => setSelectedFolder(crumb.id)}
                  className={`truncate ${
                    i === getBreadcrumbs().length - 1 ? 'text-foreground font-medium' : 'text-muted-foreground hover:text-foreground'
                  }`}
                >
                  {crumb.name}
                </button>
              </div>
            ))}
            {selectedFolder === 'unfiled' && (
              <>
                <ChevronRight className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                <span className="text-foreground font-medium">Unfiled</span>
              </>
            )}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {canCustody && (
              <button
                onClick={() => setShowDeleted(true)}
                className="flex items-center gap-1.5 px-3 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-xs hover:opacity-90"
              >
                <History className="w-3.5 h-3.5" /> Recently deleted
              </button>
            )}
            {selectedFolder && (
              <div className="relative">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground" />
                <input aria-label="Search documents"
                  type="text"
                  placeholder="Search..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="pl-8 pr-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-xs focus:outline-none focus:ring-2 focus:ring-ring w-48"
                />
              </div>
            )}
            {canUpload && (
              <button
                onClick={() => setShowUpload(!showUpload)}
                className="flex items-center gap-1.5 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-xs font-medium hover:opacity-90"
              >
                <Upload className="w-3.5 h-3.5" /> Upload
              </button>
            )}
          </div>
        </div>

        {/* Upload panel */}
        {showUpload && canUpload && (
          <div className="px-4 py-3 border-b border-border bg-muted/20">
            <p className="text-xs text-muted-foreground mb-2">
              Uploading to: <span className="text-foreground font-medium">
                {selectedFolderObj ? selectedFolderObj.name : 'Unfiled'}
              </span>
            </p>
            <DocumentUploadForm
              entityType="general"
              entityId={null}
              folderId={selectedFolderObj ? selectedFolder : null}
              onUploaded={refreshAfterUpload}
              onCancel={() => setShowUpload(false)}
            />
          </div>
        )}

        {/* Document list */}
        <div className="flex-1 overflow-y-auto">
          {!selectedFolder && (
            <div className="flex flex-col items-center justify-center h-full text-center p-8">
              <FolderOpen className="w-16 h-16 text-muted-foreground/30 mb-4" />
              <h3 className="text-lg font-semibold text-foreground mb-2">Document Storage</h3>
              <p className="text-sm text-muted-foreground max-w-md">
                Select a folder from the sidebar to view its documents, or click Upload to add
                a document. Use folders to organize certifications, insurance documents,
                FAA authorizations, forms, maintenance records, and more.
              </p>
            </div>
          )}
          {selectedFolder && docsLoading && (
            <div className="flex items-center justify-center h-32">
              <div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" />
            </div>
          )}
          {selectedFolder && !docsLoading && filteredDocs.length === 0 && (
            <div className="flex flex-col items-center justify-center h-full text-center p-8">
              <FileText className="w-12 h-12 text-muted-foreground/30 mb-3" />
              <p className="text-sm text-muted-foreground">
                {search ? 'No matching documents found.' : 'No documents in this folder yet.'}
              </p>
              <p className="text-xs text-muted-foreground mt-1">
                Click Upload above to add a document to this folder.
              </p>
            </div>
          )}
          {selectedFolder && !docsLoading && filteredDocs.length > 0 && (
            <table className="w-full">
              <thead className="sticky top-0 bg-card border-b border-border">
                <tr className="text-xs text-muted-foreground">
                  <th className="text-left px-4 py-2.5 font-medium">Name</th>
                  <th className="text-left px-4 py-2.5 font-medium w-28">Type</th>
                  <th className="text-right px-4 py-2.5 font-medium w-24">Size</th>
                  <th className="text-left px-4 py-2.5 font-medium w-32">Date</th>
                  <th className="text-right px-4 py-2.5 font-medium w-20">Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredDocs.map(doc => (
                  <tr key={doc.id} className="border-b border-border/50 hover:bg-muted/30 transition-colors">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        {getFileIcon(doc.mime_type)}
                        {editingDoc === doc.id ? (
                          <div className="flex items-center gap-1.5 min-w-0 flex-1">
                            <input aria-label="Document title"
                              ref={focusOnMount}
                              type="text"
                              value={editDocTitle}
                              onChange={(e) => setEditDocTitle(e.target.value)}
                              onKeyDown={(e) => { if (e.key === 'Enter') { void handleRenameDocument(doc.id) } if (e.key === 'Escape') { setEditingDoc(null) } }}
                              className="flex-1 px-2 py-1 bg-secondary border border-border rounded text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                            />
                            <button aria-label="Save name" onClick={() => handleRenameDocument(doc.id)} className="p-1 text-primary hover:opacity-80"><Save className="w-3.5 h-3.5" /></button>
                            <button aria-label="Cancel renaming" onClick={() => setEditingDoc(null)} className="p-1 text-muted-foreground hover:text-foreground"><X className="w-3.5 h-3.5" /></button>
                          </div>
                        ) : (
                          <div className="min-w-0">
                            <p className="text-sm font-medium text-foreground truncate">{doc.title || doc.filename}</p>
                            {doc.title && doc.filename && doc.title !== doc.filename && (
                              <p className="text-xs text-muted-foreground truncate">{doc.filename}</p>
                            )}
                            {doc.legal_hold && (
                              <p className="flex items-center gap-1 text-xs text-warning"><Lock className="w-3 h-3" /> Legal hold</p>
                            )}
                          </div>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-medium bg-muted text-muted-foreground">
                        {doc.document_type || doc.entity_type || '—'}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right text-sm text-muted-foreground">
                      {formatSize(doc.file_size_bytes)}
                    </td>
                    <td className="px-4 py-3 text-sm text-muted-foreground">
                      {formatDate(doc.uploaded_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <button
                          onClick={async () => {
                            try {
                              await api.openFile(`/documents/${doc.id}/view`)
                            } catch (err) {
                              toast.error(err.message || 'Could not open document')
                            }
                          }}
                          className="text-xs text-primary hover:opacity-80 px-1.5 py-1"
                        >
                          View
                        </button>
                        {/* Only an admin releases a hold. */}
                        {canCustody && (!doc.legal_hold || isAdmin) && (
                          <button
                            onClick={() => toggleHold(doc)}
                            className={`p-1 rounded hover:bg-amber-500/10 ${doc.legal_hold ? 'text-warning' : 'text-muted-foreground hover:text-warning'}`}
                            title={doc.legal_hold ? 'Release legal hold' : 'Place on legal hold'}
                            aria-label={doc.legal_hold ? 'Release legal hold' : 'Place on legal hold'}
                          >
                            <Lock className="w-3.5 h-3.5" />
                          </button>
                        )}
                        {canRecord('files.edit', ownsDocument(user, doc)) && (
                          <>
                            {!doc.legal_hold && (
                              <button
                                onClick={() => { setEditingDoc(doc.id); setEditDocTitle(doc.title || doc.filename || '') }}
                                className="p-1 text-muted-foreground hover:text-foreground rounded hover:bg-accent/30"
                                title="Rename"
                                aria-label="Edit"
                              >
                                <Edit2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                            <div className="relative">
                              <button
                                onClick={() => setMovingDoc(movingDoc === doc.id ? null : doc.id)}
                                className="p-1 text-muted-foreground hover:text-foreground rounded hover:bg-accent/30"
                                title="Move to folder"
                              >
                                <FolderInput className="w-3.5 h-3.5" />
                              </button>
                              {movingDoc === doc.id && (
                                <div className="absolute right-0 top-full mt-1 w-48 bg-card border border-border rounded-lg shadow-xl z-20 py-1 max-h-48 overflow-y-auto">
                                  {folders.map(f => (
                                    <button
                                      key={f.id}
                                      onClick={() => handleMoveDocument(doc.id, f.id)}
                                      className={`w-full text-left px-3 py-1.5 text-sm hover:bg-accent/30 ${doc.folder_id === f.id ? 'text-primary font-medium' : 'text-foreground'}`}
                                    >
                                      {f.name}
                                    </button>
                                  ))}
                                </div>
                              )}
                            </div>
                            {!doc.legal_hold && (
                              <button
                                onClick={() => setConfirmDeleteDoc(doc)}
                                className="p-1 text-muted-foreground hover:text-destructive rounded hover:bg-destructive/10"
                                title="Delete"
                                aria-label="Delete"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {/* Footer */}
        {selectedFolder && selectedFolderObj && (
          <div className="flex items-center justify-between px-4 py-2 border-t border-border text-xs text-muted-foreground">
            <span>{filteredDocs.length} document{filteredDocs.length === 1 ? '' : 's'}</span>
            {selectedFolderObj.description && <span>{selectedFolderObj.description}</span>}
          </div>
        )}
      </div>

      <RecentlyDeletedModal kind="documents" open={showDeleted} onClose={() => setShowDeleted(false)} onChanged={refreshAfterRestore} />
      {releasing && (
        <ReleaseHoldDialog itemName={releasing.title || releasing.filename} onSubmit={releaseHold}
          onClose={() => setReleasing(null)} />
      )}
      <ConfirmDialog
        open={!!confirmDeleteFolder}
        onClose={() => setConfirmDeleteFolder(null)}
        onConfirm={() => handleDeleteFolder(confirmDeleteFolder)}
        title="Delete Folder"
        message='Delete this folder? Documents will be moved to "Unfiled".'
        confirmLabel="Delete"
      />
      <ConfirmDialog
        open={!!confirmDeleteDoc}
        onClose={() => setConfirmDeleteDoc(null)}
        onConfirm={() => handleDeleteDocument(confirmDeleteDoc)}
        title="Delete Document"
        message="Move this document to Recently deleted? A supervisor can restore it."
        confirmLabel="Delete"
      />
    </div>
  )
}
