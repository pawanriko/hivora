import React from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter'
import './tokens.css'
import { AuthGate } from './Auth'
import App from './App'

createRoot(document.getElementById('root')!).render(<React.StrictMode><AuthGate><App /></AuthGate></React.StrictMode>)
