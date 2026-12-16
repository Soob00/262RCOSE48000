import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import { DEFAULT_META, serverMeta } from './api.ts'
import { loadTaxonomy } from './taxonomy.ts'
import './index.css'

async function start() {
  const blind = new URLSearchParams(location.search).has('blind')
  const config = blind ? DEFAULT_META : await serverMeta().catch(() => null)
  if (config) loadTaxonomy(config.taxonomy)
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App config={config ?? DEFAULT_META} offline={!config} blind={blind} />
    </StrictMode>,
  )
}

void start()
