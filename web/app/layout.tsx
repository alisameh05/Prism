import type { Metadata, Viewport } from 'next'
import { Geist, Geist_Mono } from 'next/font/google'
import { AppShell } from '@/components/prism/app-shell'
import { prismThemeScript } from '@/lib/prism/theme'
import './globals.css'

// next/font downloads these once at build time and serves them from the app, so the demo runs offline.
const geist = Geist({ subsets: ['latin'], variable: '--prism-font-geist', display: 'swap' })
const geistMono = Geist_Mono({ subsets: ['latin'], variable: '--prism-font-geist-mono', display: 'swap' })

export const metadata: Metadata = {
  title: { default: 'Prism — See beyond the request', template: '%s · Prism' },
  description: 'A local workspace for HTTP request analysis, threat insights, and model evaluation.',
  applicationName: 'Prism',
  icons: {
    icon: [
      { url: '/icon-dark-32x32.png', media: '(prefers-color-scheme: dark)' },
      { url: '/icon.svg', type: 'image/svg+xml' },
    ],
    apple: '/apple-icon.png',
  },
}

export const viewport: Viewport = {
  colorScheme: 'light dark',
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#F5F7FA' },
    { media: '(prefers-color-scheme: dark)', color: '#0B0F14' },
  ],
  width: 'device-width',
  initialScale: 1,
  userScalable: true,
}

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${geist.variable} ${geistMono.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: prismThemeScript }} />
      </head>
      <body className="antialiased">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  )
}
