// Not a client module: the root layout inlines this script so the first paint already has the theme.
export const THEME_KEY = "journal-theme";
export const themeScript = `try{var t=localStorage.getItem(${JSON.stringify(THEME_KEY)})}catch(e){}document.documentElement.dataset.theme=t==="dark"||t==="light"?t:matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";`;
