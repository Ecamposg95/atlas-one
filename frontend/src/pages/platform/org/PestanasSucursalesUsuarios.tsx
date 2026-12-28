import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PlatformBranch, PlatformUser } from '../../../api/platform'
import { StatusBadge } from '../../../components/platform/StatusBadge'
import { TablaDesplazable } from '../../../components/ui/TablaDesplazable'
import { card, tableHeadCell, tableCell } from './estilosDetalle'

type Tab = 'branches' | 'users'

/** Pestañas Sucursales / Usuarios de la ficha de organización (fase 5, 2026-12-15). */
export function PestanasSucursalesUsuarios({ id, branches, users }: {
  id: number
  branches: PlatformBranch[]
  users: PlatformUser[]
}) {
  const [tab, setTab] = useState<Tab>('branches')
  const counts = { branches: branches.length, users: users.length }
  return (
    <section style={{ ...card, padding: 0, overflow: 'hidden' }}>
      <div style={{
        display: 'flex',
        borderBottom: '1px solid var(--p-border)',
        background: 'var(--p-surface)',
      }}>
        {([
          { key: 'branches', label: `Sucursales (${counts.branches})`, icon: 'fa-store' },
          { key: 'users', label: `Usuarios (${counts.users})`, icon: 'fa-users' },
        ] as { key: Tab; label: string; icon: string }[]).map(t => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            style={{
              background: 'transparent',
              color: tab === t.key ? 'var(--p-teal)' : 'var(--p-muted)',
              border: 'none',
              borderBottom: `2px solid ${tab === t.key ? 'var(--p-teal)' : 'transparent'}`,
              padding: '12px 18px',
              fontSize: 12,
              fontWeight: 600,
              cursor: 'pointer',
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
            }}
          >
            <i className={`fa-solid ${t.icon}`} />
            {t.label}
          </button>
        ))}
        <div style={{ flex: 1 }} />
        <Link
          to={tab === 'branches' ? `/platform/branches?org=${id}` : `/platform/users?org=${id}`}
          style={{
            alignSelf: 'center',
            marginRight: 12,
            fontSize: 11,
            color: 'var(--p-cyan)',
            textDecoration: 'none',
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: '0.06em',
          }}
        >
          Ver todos <i className="fa-solid fa-arrow-right" style={{ marginLeft: 4 }} />
        </Link>
      </div>

      {tab === 'branches' && (
        <TablaDesplazable>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead style={{ background: 'var(--p-surface-2)' }}>
              <tr>
                <th style={tableHeadCell}>Sucursal</th>
                <th style={tableHeadCell}>Tipo</th>
                <th style={tableHeadCell}>Dirección</th>
                <th style={tableHeadCell}>Estado</th>
              </tr>
            </thead>
            <tbody>
              {branches.length === 0 ? (
                <tr><td colSpan={4} style={{ ...tableCell, textAlign: 'center', color: 'var(--p-muted)', padding: '2rem' }}>Sin sucursales</td></tr>
              ) : branches.map(b => (
                <tr key={b.id}>
                  <td style={tableCell}>
                    <div style={{ fontWeight: 600 }}>{b.name}</div>
                    <div style={{ fontSize: 11, color: 'var(--p-muted)', fontFamily: 'monospace' }}>#{b.id}</div>
                  </td>
                  <td style={tableCell}>
                    <span style={{
                      background: 'var(--p-surface-2)',
                      color: 'var(--p-text)',
                      padding: '2px 8px',
                      borderRadius: 4,
                      fontFamily: 'monospace',
                      fontSize: 11,
                    }}>{b.branch_type}</span>
                  </td>
                  <td style={{ ...tableCell, color: 'var(--p-muted)' }}>{b.address || '—'}</td>
                  <td style={tableCell}>
                    {b.is_active ? <StatusBadge status="active" /> : <StatusBadge status="inactive" />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TablaDesplazable>
      )}

      {tab === 'users' && (
        <TablaDesplazable>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead style={{ background: 'var(--p-surface-2)' }}>
              <tr>
                <th style={tableHeadCell}>Usuario</th>
                <th style={tableHeadCell}>Rol</th>
                <th style={tableHeadCell}>Email</th>
                <th style={tableHeadCell}>Estado</th>
              </tr>
            </thead>
            <tbody>
              {users.length === 0 ? (
                <tr><td colSpan={4} style={{ ...tableCell, textAlign: 'center', color: 'var(--p-muted)', padding: '2rem' }}>Sin usuarios</td></tr>
              ) : users.map(u => (
                <tr key={u.id}>
                  <td style={tableCell}>
                    <div style={{ fontWeight: 600 }}>{u.full_name || u.username}</div>
                    <div style={{ fontSize: 11, color: 'var(--p-muted)', fontFamily: 'monospace' }}>@{u.username}</div>
                  </td>
                  <td style={tableCell}>
                    <span style={{
                      background: 'var(--p-surface-2)',
                      color: 'var(--p-text)',
                      padding: '2px 8px',
                      borderRadius: 4,
                      fontFamily: 'monospace',
                      fontSize: 11,
                    }}>{u.role}</span>
                  </td>
                  <td style={{ ...tableCell, color: 'var(--p-muted)' }}>{u.email || '—'}</td>
                  <td style={tableCell}>
                    {u.is_active ? <StatusBadge status="active" /> : <StatusBadge status="inactive" />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TablaDesplazable>
      )}
    </section>

  )
}
