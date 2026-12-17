import { OrgDependencies } from '../../../api/platform'
import { buttonSecondary } from './estilosDetalle'

// Confirmaciones de la ficha de organización (separadas en la fase 5, 2026-12-15).

export function SimpleConfirm({
  open, title, message, confirmLabel = 'Confirmar', destructive, busy, onClose, onConfirm,
}: {
  open: boolean; title: string; message: React.ReactNode; confirmLabel?: string
  destructive?: boolean; busy?: boolean; onClose: () => void; onConfirm: () => void
}) {
  if (!open) return null
  const accent = destructive ? 'var(--p-danger)' : 'var(--p-teal)'
  return (
    <div onClick={onClose} style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.7)',
      zIndex: 1100, display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div onClick={e => e.stopPropagation()} style={{
        background: 'var(--p-surface)', border: `1px solid ${accent}`,
        borderRadius: 6, padding: 20, width: 460, maxWidth: '90vw',
      }}>
        <h3 style={{ margin: 0, color: 'var(--p-text)', fontSize: '1rem', fontWeight: 600 }}>{title}</h3>
        <div style={{ color: 'var(--p-muted)', fontSize: '0.85rem', margin: '10px 0 16px' }}>{message}</div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button onClick={onClose} disabled={busy} style={buttonSecondary}>Cancelar</button>
          <button
            onClick={onConfirm}
            disabled={busy}
            style={{
              background: accent, color: destructive ? '#fff' : 'var(--dax-on-accent)',
              fontWeight: 600, border: 'none', padding: '8px 16px',
              borderRadius: 4, fontSize: 12, cursor: 'pointer',
              opacity: busy ? 0.5 : 1,
            }}
          >
            {busy ? '...' : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}

// Modal for delete-blocked-by-deps (informational, non-confirmable).
export function DepsBlockedModal({
  open, orgName, deps, onClose, onArchive, canArchive,
}: {
  open: boolean; orgName: string; deps: OrgDependencies | null
  onClose: () => void; onArchive?: () => void; canArchive: boolean
}) {
  if (!open) return null
  return (
    <div onClick={onClose} style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.7)',
      zIndex: 1100, display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div onClick={e => e.stopPropagation()} style={{
        background: 'var(--p-surface)', border: '1px solid var(--p-warning)',
        borderRadius: 6, padding: 20, width: 460, maxWidth: '90vw',
      }}>
        <h3 style={{ margin: 0, color: 'var(--p-text)', fontSize: '1rem', fontWeight: 600 }}>
          <i className="fa-solid fa-triangle-exclamation" style={{ color: 'var(--p-warning)', marginRight: 8 }} />
          Eliminación bloqueada
        </h3>
        <p style={{ color: 'var(--p-muted)', fontSize: '0.85rem', margin: '8px 0 12px' }}>
          <strong style={{ color: 'var(--p-text)' }}>{orgName}</strong> tiene dependencias activas. Para eliminar,
          primero debes archivarla o migrar/eliminar:
        </p>
        <ul style={{
          margin: '0 0 16px', padding: 12,
          background: 'rgba(245,158,11,0.05)',
          border: '1px solid rgba(245,158,11,0.2)',
          borderRadius: 4, listStyle: 'none',
          color: 'var(--p-warning)', fontSize: 12,
        }}>
          {(deps?.branches ?? 0) > 0 && (
            <li><i className="fa-solid fa-circle-dot" style={{ fontSize: 6, marginRight: 8 }} />{deps?.branches} sucursal(es)</li>
          )}
          {(deps?.users ?? 0) > 0 && (
            <li><i className="fa-solid fa-circle-dot" style={{ fontSize: 6, marginRight: 8 }} />{deps?.users} usuario(s) asociado(s)</li>
          )}
        </ul>
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button onClick={onClose} style={buttonSecondary}>Cerrar</button>
          {canArchive && onArchive && (
            <button onClick={onArchive} style={{
              background: 'var(--p-warning)', color: '#000', fontWeight: 600,
              border: 'none', padding: '8px 16px', borderRadius: 4, fontSize: 12, cursor: 'pointer',
            }}>
              <i className="fa-solid fa-box-archive" style={{ marginRight: 6 }} />
              Archivar en su lugar
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
