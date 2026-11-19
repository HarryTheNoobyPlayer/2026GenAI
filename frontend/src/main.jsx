import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import BgCanvas from './components/BgCanvas'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <BgCanvas />
    <App />
  </React.StrictMode>
)
