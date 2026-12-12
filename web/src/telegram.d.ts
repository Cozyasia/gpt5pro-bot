export {};

declare global {
  interface Window {
    Telegram?: {
      WebApp?: {
        initData?: string;
        ready?: () => void;
        expand?: () => void;
        BackButton?: {
          show: () => void;
          hide: () => void;
          onClick: (callback: () => void) => void;
          offClick: (callback: () => void) => void;
        };
        openLink?: (url: string, options?: { try_instant_view?: boolean }) => void;
        openTelegramLink?: (url: string) => void;
        downloadFile?: (params: { url: string; file_name: string }, callback?: (accepted: boolean) => void) => void;
      };
      Login?: {
        auth: (
          options: { client_id: number; scope?: string[]; lang?: string; nonce?: string },
          callback: (result: { id_token?: string; error?: string }) => void,
        ) => void;
        close?: () => void;
      };
    };
  }
}
