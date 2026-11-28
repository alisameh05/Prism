import type { Metadata, Viewport } from 'next'
import { Inter } from 'next/font/google'
import { AppShell } from '@/components/prism/app-shell'
import './globals.css'

const inter = Inter({ subsets: ['latin'], variable: '--prism-font-inter', display: 'swap' })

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
  colorScheme: 'dark',
  themeColor: '#08090A',
  width: 'device-width',
  initialScale: 1,
  userScalable: true,
}

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`antialiased ${inter.variable}`}>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  )
}
