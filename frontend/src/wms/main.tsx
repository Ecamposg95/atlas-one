import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../index.css'
import '../styles/atlas-one.css'
import '../styles/motion.css'
import { WmsApp } from './WmsApp'
import { ConfirmDialogProvider } from '../components/ui/ConfirmDialog'
import { applyMotionFlag } from '../theme/motion'
import { instalarRecargaPorChunkViejo } from '../utils/recargaPorChunkViejo'

instalarRecargaPorChunkViejo()

// Mismo tema que la app principal (cada subdominio guarda el suyo).
document.documentElement.classList.add(localStorage.getItem('atlas_theme') ?? 'dark')
applyMotionFlag(document.documentElement)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConfirmDialogProvider>
      <WmsApp />
    </ConfirmDialogProvider>
  </StrictMode>,
)
