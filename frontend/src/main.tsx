import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './styles/atlas-one.css'
import './styles/motion.css'
import App from './App'
import { ConfirmDialogProvider } from './components/ui/ConfirmDialog'
import { applyMotionFlag } from './theme/motion'
import { instalarRecargaPorChunkViejo } from './utils/recargaPorChunkViejo'

instalarRecargaPorChunkViejo()

// Bandera local `atlas_ui_motion=0`: apaga las animaciones sin deploy.
applyMotionFlag(document.documentElement)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConfirmDialogProvider>
      <App />
    </ConfirmDialogProvider>
  </StrictMode>,
)
