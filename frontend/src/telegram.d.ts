interface TelegramWebApp {
  initData: string;
  initDataUnsafe?: { start_param?: string };
  ready(): void;
  expand(): void;
  close(): void;
}

interface Window {
  Telegram?: { WebApp?: TelegramWebApp };
}
