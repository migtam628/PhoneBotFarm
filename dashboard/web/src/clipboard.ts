/** Copy text to the clipboard. The modern way needs a secure page; the dashboard is often opened over plain http,
 *  so the old way (a hidden text box and the copy command) is the fallback. Never throws. */

export interface CopyEnv {
  writeText?: (text: string) => Promise<void>;
  legacyCopy?: (text: string) => boolean;
}

export async function copyText(text: string, env: CopyEnv): Promise<boolean> {
  if (env.writeText) {
    try {
      await env.writeText(text);
      return true;
    } catch {
      // refused (no permission, page not focused): try the old way
    }
  }
  if (env.legacyCopy) {
    try {
      return env.legacyCopy(text);
    } catch {
      return false;
    }
  }
  return false;
}

/** The real browser's two ways to copy. Looked up when called, so merely importing this file touches nothing. */
export function browserCopyEnv(): CopyEnv {
  return {
    writeText: navigator.clipboard?.writeText ? (t) => navigator.clipboard.writeText(t) : undefined,
    legacyCopy: (t) => {
      const box = document.createElement("textarea");
      box.value = t;
      box.setAttribute("readonly", "");
      box.style.cssText = "position:fixed;top:0;left:0;opacity:0";
      document.body.appendChild(box);
      try {
        box.select();
        return document.execCommand("copy");
      } finally {
        box.remove();
      }
    },
  };
}
