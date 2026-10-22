/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** API 기본 경로. 기본값 `/api` */
  readonly VITE_API_BASE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
