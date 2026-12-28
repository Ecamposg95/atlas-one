import type React from 'react'

// Estilos de la ficha de organización (`PlatformOrgDetail` y sus secciones en
// `org/`). Separados en la fase 5 (2026-12-15) al partir la ficha.

export const card: React.CSSProperties = {
  background: 'var(--p-surface)',
  border: '1px solid var(--p-border)',
  borderRadius: 6,
  padding: '1rem 1.25rem',
}

export const sectionTitle: React.CSSProperties = {
  fontSize: '0.7rem',
  color: 'var(--p-muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  fontWeight: 600,
  margin: 0,
}

export const inputStyle: React.CSSProperties = {
  width: '100%',
  background: 'var(--p-surface-2)',
  color: 'var(--p-text)',
  border: '1px solid var(--p-border)',
  borderRadius: 4,
  padding: '8px 10px',
  fontSize: 13,
  outline: 'none',
  boxSizing: 'border-box',
}

export const labelStyle: React.CSSProperties = {
  display: 'block',
  fontSize: '0.65rem',
  color: 'var(--p-muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  fontWeight: 600,
  marginBottom: 4,
}

export const buttonPrimary: React.CSSProperties = {
  background: 'var(--p-teal)',
  color: 'var(--dax-on-accent)',
  fontWeight: 600,
  border: 'none',
  padding: '8px 14px',
  borderRadius: 4,
  fontSize: 12,
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
}

export const buttonSecondary: React.CSSProperties = {
  background: 'var(--p-surface-2)',
  color: 'var(--p-text)',
  border: '1px solid var(--p-border)',
  padding: '8px 14px',
  borderRadius: 4,
  fontSize: 12,
  fontWeight: 600,
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
}

export const buttonDanger: React.CSSProperties = {
  background: 'rgba(239,68,68,0.12)',
  color: 'var(--p-danger)',
  border: '1px solid rgba(239,68,68,0.4)',
  padding: '8px 14px',
  borderRadius: 4,
  fontSize: 12,
  fontWeight: 600,
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
}

export const tableHeadCell: React.CSSProperties = {
  padding: '10px 14px',
  textAlign: 'left',
  color: 'var(--p-muted)',
  fontSize: '0.7rem',
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  fontWeight: 600,
  borderBottom: '1px solid var(--p-border)',
}

export const tableCell: React.CSSProperties = {
  padding: '10px 14px',
  borderBottom: '1px solid var(--p-border)',
  color: 'var(--p-text)',
  fontSize: 13,
  verticalAlign: 'middle',
}
