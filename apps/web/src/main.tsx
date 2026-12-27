import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import { ToastProvider } from './components/ui'
import { initTheme } from './core/prefs'
import './looks' // регистрира облиците (looks/index.ts)
import './styles.css'
import './theme/kit.css'
import './theme/buttons.css' // последен: видът на бутоните и „тук си“ се решават само тук

initTheme() // палитри + последни локални предпочитания, преди първия рендер

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ToastProvider>
      <App />
    </ToastProvider>
  </React.StrictMode>,
)
