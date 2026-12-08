import React, { useEffect, useState } from 'react';
import { Image as ImageIcon } from 'lucide-react';
import { fastApiClient } from '../services/apiClient';
import { triggerBlobFileDownload } from '../utils/excelUtils';

function isProtectedApiFileUrl(url?: string): boolean {
  if (!url) return false;
  return url.startsWith('/api/v1/files/') || url.startsWith('/files/');
}

interface AuthFileImageProps {
  src?: string;
  alt: string;
  className?: string;
}

/**
 * Displays either a legacy inline data:/blob: image or a protected /api/v1/files/{id} image
 * fetched with the current Bearer token and safely revoked on unmount.
 */
export const AuthFileImage: React.FC<AuthFileImageProps> = ({ src, alt, className = '' }) => {
  const [resolvedUrl, setResolvedUrl] = useState<string | null>(() => {
    if (!src) return null;
    return isProtectedApiFileUrl(src) ? null : src;
  });
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!src) {
      setResolvedUrl(null);
      setFailed(false);
      return;
    }
    if (!isProtectedApiFileUrl(src)) {
      setResolvedUrl(src);
      setFailed(false);
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;
    setFailed(false);

    fastApiClient
      .fetchFileBlob(src)
      .then(blob => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setResolvedUrl(objectUrl);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });

    return () => {
      cancelled = true;
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [src]);

  if (failed || !resolvedUrl) {
    return (
      <div
        className={`flex items-center justify-center bg-slate-800 border border-slate-700 text-slate-400 ${className}`}
        title={alt}
      >
        <ImageIcon className="w-5 h-5 text-sky-400" />
      </div>
    );
  }

  return <img src={resolvedUrl} alt={alt} className={className} />;
};

/**
 * Downloads either a protected FastAPI file (with Bearer auth) or a legacy data: URL.
 */
export async function downloadAuthenticatedAttachment(
  previewUrl: string,
  fileName: string,
): Promise<void> {
  if (isProtectedApiFileUrl(previewUrl)) {
    const blob = await fastApiClient.fetchFileBlob(previewUrl);
    triggerBlobFileDownload(blob, fileName);
    return;
  }
  const a = document.createElement('a');
  a.href = previewUrl;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}
