import React from 'react';
import type { Metadata, Viewport } from 'next';
import Providers from '@/components/Providers';
import '../styles/tailwind.css';

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
};

export const metadata: Metadata = {
  title: 'SkillMatch Dispatch — Real-Time Emergency Responder Allocation',
  description:
    'AI-powered disaster responder matching and priority dispatch using semantic embeddings and optimal linear assignment.',
  icons: {
    icon: [{ url: '/favicon.ico', type: 'image/x-icon' }],
  },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body suppressHydrationWarning>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
