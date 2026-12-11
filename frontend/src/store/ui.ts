import { create } from "zustand";

export type ToastKind = "success" | "error" | "info" | "warn";

export interface Toast {
  id: string;
  kind: ToastKind;
  title: string;
  detail?: string;
}

interface UiState {
  paletteOpen: boolean;
  toasts: Toast[];
  inspectorOpen: boolean;
  setPalette: (open: boolean) => void;
  toggleInspector: () => void;
  push: (toast: Omit<Toast, "id">) => void;
  dismiss: (id: string) => void;
}

let counter = 0;

export const useUi = create<UiState>((set) => ({
  paletteOpen: false,
  toasts: [],
  inspectorOpen: true,
  setPalette: (paletteOpen) => set({ paletteOpen }),
  toggleInspector: () => set((state) => ({ inspectorOpen: !state.inspectorOpen })),
  push: (toast) => {
    const id = `toast_${Date.now()}_${counter++}`;
    set((state) => ({ toasts: [...state.toasts.slice(-3), { ...toast, id }] }));
    window.setTimeout(() => {
      set((state) => ({ toasts: state.toasts.filter((item) => item.id !== id) }));
    }, 5200);
  },
  dismiss: (id) => set((state) => ({ toasts: state.toasts.filter((item) => item.id !== id) })),
}));

export const notify = {
  success: (title: string, detail?: string) => useUi.getState().push({ kind: "success", title, detail }),
  error: (title: string, detail?: string) => useUi.getState().push({ kind: "error", title, detail }),
  info: (title: string, detail?: string) => useUi.getState().push({ kind: "info", title, detail }),
  warn: (title: string, detail?: string) => useUi.getState().push({ kind: "warn", title, detail }),
};
