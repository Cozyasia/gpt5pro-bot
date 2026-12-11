export {};

declare global {
  interface Window {
    Telegram?: {
      WebApp?: {
        initData?: string;
        openLink?: (url: string, options?: { try_instant_view?: boolean }) => void;
        openTelegramLink?: (url: string) => void;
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
