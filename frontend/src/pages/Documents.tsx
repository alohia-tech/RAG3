import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from '../components/ui/button';
import { Card } from '../components/ui/card';
import { useAuth } from '../lib/auth';
import { listDocuments, deleteDocument, uploadDocument } from '../lib/api';

interface Document {
  id: string;
  filename: string;
  status: 'pending' | 'processing' | 'completed' | 'failed';
  error?: string;
  chunk_count: number;
  size_bytes: number;
  created_at: string;
}

export function DocumentsPage() {
  const { user, loading: authLoading } = useAuth();
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [uploadingDocId, setUploadingDocId] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState<Record<string, { stage: string; progress: number }>>({});

  // Load documents on mount (no auth required for testing)
  useEffect(() => {
    if (!authLoading) {
      loadDocuments();
    }
  }, [authLoading]);

  // Poll for status updates while documents are processing
  useEffect(() => {
    if (uploadingDocId) {
      const interval = setInterval(loadDocuments, 1000);
      return () => clearInterval(interval);
    }
  }, [uploadingDocId]);

  async function loadDocuments() {
    try {
      setLoading(true);
      const docs = await listDocuments();
      setDocuments(docs);

      // Check if uploading document is now completed
      if (uploadingDocId) {
        const doc = docs.find(d => d.id === uploadingDocId);
        if (doc) {
          if (doc.status === 'completed') {
            setUploadProgress(prev => ({
              ...prev,
              [uploadingDocId]: { stage: 'Complete!', progress: 100 }
            }));
            setTimeout(() => {
              setUploadingDocId(null);
              setUploadProgress({});
            }, 2000);
          } else if (doc.status === 'processing') {
            setUploadProgress(prev => ({
              ...prev,
              [uploadingDocId]: { stage: 'Processing...', progress: 50 }
            }));
          } else if (doc.status === 'pending') {
            setUploadProgress(prev => ({
              ...prev,
              [uploadingDocId]: { stage: 'Queued...', progress: 25 }
            }));
          }
        }
      }
    } catch (error) {
      console.error('Failed to load documents:', error);
    } finally {
      setLoading(false);
    }
  }

  async function handleUpload(file: File) {
    if (!file) return;

    try {
      setUploading(true);
      const result = await uploadDocument(file);

      // Track the new document
      const docId = (result as any).document?.id;
      if (docId) {
        setUploadingDocId(docId);
        setUploadProgress({
          [docId]: { stage: 'Uploaded, initializing...', progress: 10 }
        });
      }

      // Show action message (Module 3 deduplication)
      const action = (result as any).action;
      const message = (result as any).message;

      if (action === 'unchanged') {
        alert('File unchanged - no duplicate chunks created');
      } else if (action === 'update') {
        alert(message);
      } else {
        alert('Document uploaded - ingestion in progress');
      }

      // Immediately load fresh document list from server
      await loadDocuments();
    } catch (error) {
      console.error('Upload failed:', error);
      alert('Failed to upload file');
      setUploading(false);
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(docId: string) {
    if (!confirm('Delete this document?')) return;

    try {
      await deleteDocument(docId);
      setDocuments(documents.filter(d => d.id !== docId));
    } catch (error) {
      console.error('Delete failed:', error);
      alert('Failed to delete document');
    }
  }

  function handleDrag(e: React.DragEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  }

  function handleDrop(e: React.DragEvent) {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    
    const files = e.dataTransfer.files;
    if (files.length > 0) {
      handleUpload(files[0]);
    }
  }

  if (authLoading) return <div className="p-4">Loading...</div>;

  return (
    <div className="p-4 max-w-4xl">
      <div className="flex justify-between items-center mb-6">
        <h1 className="text-2xl font-bold">Documents</h1>
        <Button onClick={() => navigate('/')} variant="outline">
          Back to Chat
        </Button>
      </div>

      {/* Upload area */}
      <Card className={`p-8 border-2 border-dashed mb-6 cursor-pointer transition ${
        dragActive ? 'border-blue-500 bg-blue-50' : 'border-gray-300'
      }`}
        onDragEnter={handleDrag}
        onDragLeave={handleDrag}
        onDragOver={handleDrag}
        onDrop={handleDrop}
      >
        <div className="text-center">
          <p className="mb-4 text-gray-700">Drag and drop your file here, or click to select</p>
          <input
            ref={fileInputRef}
            type="file"
            hidden
            onChange={(e) => e.target.files && handleUpload(e.target.files[0])}
            accept=".pdf,.docx,.html,.htm,.txt,.md"
            disabled={uploading}
          />
          <Button
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
          >
            {uploading ? 'Uploading...' : 'Select File'}
          </Button>
          <p className="text-sm text-gray-500 mt-4">
            Supported: PDF, DOCX, HTML, TXT, Markdown
          </p>
        </div>
      </Card>

      {/* Upload progress */}
      {uploadingDocId && uploadProgress[uploadingDocId] && (
        <Card className="p-4 mb-6 bg-blue-50 border-blue-200">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-medium text-blue-900">
              {uploadProgress[uploadingDocId].stage}
            </span>
            <span className="text-xs text-blue-700">
              {uploadProgress[uploadingDocId].progress}%
            </span>
          </div>
          <div className="w-full bg-blue-200 rounded-full h-2">
            <div
              className="bg-blue-600 h-2 rounded-full transition-all duration-300"
              style={{ width: `${uploadProgress[uploadingDocId].progress}%` }}
            ></div>
          </div>
        </Card>
      )}

      {/* Documents list */}
      {loading ? (
        <p>Loading documents...</p>
      ) : documents.length === 0 ? (
        <p className="text-gray-500">No documents yet. Upload one to get started!</p>
      ) : (
        <div className="space-y-3">
          {documents.map(doc => (
            <Card key={doc.id} className="p-4 flex justify-between items-center">
              <div className="flex-1">
                <h3 className="font-semibold">{doc.filename}</h3>
                <div className="flex gap-4 text-sm text-gray-600 mt-1">
                  <span>Status: <span className={`font-medium ${
                    doc.status === 'completed' ? 'text-green-600' :
                    doc.status === 'failed' ? 'text-red-600' :
                    'text-yellow-600'
                  }`}>{doc.status}</span></span>
                  <span>Chunks: {doc.chunk_count}</span>
                  <span>Size: {(doc.size_bytes / 1024).toFixed(1)} KB</span>
                </div>
                {doc.error && <p className="text-sm text-red-600 mt-1">{doc.error}</p>}
              </div>
              <Button
                variant="destructive"
                size="sm"
                onClick={() => handleDelete(doc.id)}
                disabled={doc.status === 'processing' || doc.status === 'pending'}
              >
                Delete
              </Button>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
