import '@fontsource-variable/literata'
import '@fontsource-variable/literata/wght-italic.css'
import '@fontsource-variable/public-sans'
import { Amplify } from 'aws-amplify'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { App } from './App'
import './index.css'

// GitHub Actions sets these when it builds the site; the defaults are dev2's. They are public ids, not secrets.
Amplify.configure({
  Auth: {
    Cognito: {
      userPoolId: import.meta.env.VITE_USER_POOL_ID ?? 'us-east-1_jDkcLNyl9',
      userPoolClientId: import.meta.env.VITE_USER_POOL_CLIENT_ID ?? '4l59sn2qrok6hpp52jnt0qu067',
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>,
)
