import { create } from 'zustand';

interface Detection {
  id: string;
  listener_id: string;
  species_code: string;
  common_name: string;
  scientific_name: string;
  confidence: number;
  detected_at: string;
  audio_clip_path?: string;
}

interface Listener {
  id: string;
  location: string;
  status: string;
  last_seen: string;
}

interface AppState {
  // Auth
  token: string | null;
  setToken: (token: string | null) => void;

  // Detections
  detections: Detection[];
  setDetections: (detections: Detection[]) => void;
  addDetection: (detection: Detection) => void;

  // Listeners
  listeners: Listener[];
  setListeners: (listeners: Listener[]) => void;

  // UI
  theme: 'light' | 'dark';
  toggleTheme: () => void;
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
}

export const useAppStore = create<AppState>((set) => ({
  token: localStorage.getItem('token'),
  setToken: (token) => {
    if (token) {
      localStorage.setItem('token', token);
    } else {
      localStorage.removeItem('token');
    }
    set({ token });
  },

  detections: [],
  setDetections: (detections) => set({ detections }),
  addDetection: (detection) =>
    set((state) => ({ detections: [detection, ...state.detections] })),

  listeners: [],
  setListeners: (listeners) => set({ listeners }),

  theme: 'light',
  toggleTheme: () =>
    set((state) => ({ theme: state.theme === 'light' ? 'dark' : 'light' })),
  sidebarOpen: true,
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
}));
