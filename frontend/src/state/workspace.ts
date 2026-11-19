import { create } from 'zustand';

/** UI-only workspace state. Never holds backend execution state. */
interface WorkspaceState {
  selectedProductId: string | null;
  setSelectedProductId: (id: string | null) => void;
}

export const useWorkspaceStore = create<WorkspaceState>()((set) => ({
  selectedProductId: null,
  setSelectedProductId: (selectedProductId) => set({ selectedProductId }),
}));
