import { useCallback, useEffect, useRef, useState } from 'react'
import type { Job } from './api'

/** What gets your attention when a job is waiting for you to solve the CAPTCHA and press Search. */
export type AlertPrefs = { sound: boolean; notify: boolean }

const KEY = 'mj-alerts'
const DEFAULTS: AlertPrefs = { sound: true, notify: false } // notifications need a click to grant permission

function load(): AlertPrefs {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || '{}') }
  } catch {
    return DEFAULTS
  }
}

let audio: AudioContext | null = null

/** Two short tones. Browsers only let a page play sound after the user has clicked something on it. */
function beep() {
  try {
    audio ??= new AudioContext()
    if (audio.state === 'suspended') void audio.resume()
    const t0 = audio.currentTime
    ;[660, 880].forEach((hz, i) => {
      const osc = audio!.createOscillator()
      const gain = audio!.createGain()
      osc.frequency.value = hz
      gain.gain.setValueAtTime(0.0001, t0 + i * 0.22)
      gain.gain.exponentialRampToValueAtTime(0.25, t0 + i * 0.22 + 0.02)
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + i * 0.22 + 0.18)
      osc.connect(gain).connect(audio!.destination)
      osc.start(t0 + i * 0.22)
      osc.stop(t0 + i * 0.22 + 0.2)
    })
  } catch {
    /* no audio available: the title and notification still work */
  }
}

/**
 * While `active` is waiting for the CAPTCHA: flash the tab title, beep, and (if enabled) show a desktop
 * notification, repeating the beep every 30 s until you act. Everything stops the moment the wait ends.
 */
export function useCaptchaAlert(active: Partial<Job> | null) {
  const [prefs, setPrefs] = useState<AlertPrefs>(load)
  const [permission, setPermission] = useState<NotificationPermission | 'unsupported'>(() =>
    'Notification' in window ? Notification.permission : 'unsupported')
  const waiting = !!active?.waiting_captcha
  const windowNo = active?.current_window
  const jobId = active?.id
  const prefsRef = useRef(prefs)
  prefsRef.current = prefs

  const update = useCallback((patch: Partial<AlertPrefs>) => {
    setPrefs((p) => {
      const next = { ...p, ...patch }
      localStorage.setItem(KEY, JSON.stringify(next))
      return next
    })
  }, [])

  const toggleSound = useCallback(() => {
    const on = !prefsRef.current.sound
    update({ sound: on })
    if (on) beep() // also unlocks audio for later, and lets you hear what it sounds like
  }, [update])

  const toggleNotify = useCallback(async () => {
    if (prefsRef.current.notify) return update({ notify: false })
    if (!('Notification' in window)) return
    const result = Notification.permission === 'default' ? await Notification.requestPermission() : Notification.permission
    setPermission(result)
    update({ notify: result === 'granted' })
  }, [update])

  useEffect(() => {
    if (!waiting) return
    const baseTitle = document.title
    const label = windowNo ? `CAPTCHA needed (window ${windowNo})` : 'CAPTCHA needed'
    let note: Notification | null = null
    if (prefsRef.current.sound) beep()
    if (prefsRef.current.notify && 'Notification' in window && Notification.permission === 'granted') {
      note = new Notification(label, {
        body: 'Solve the reCAPTCHA in the browser window, then press Search. The job continues by itself.',
        tag: `mj-captcha-${jobId}`,
        requireInteraction: true,
      })
      note.onclick = () => { window.focus(); note?.close() }
    }
    let flip = false
    const title = window.setInterval(() => { flip = !flip; document.title = flip ? `⚠ ${label}` : baseTitle }, 1000)
    const repeat = window.setInterval(() => { if (prefsRef.current.sound) beep() }, 30_000)
    return () => {
      window.clearInterval(title)
      window.clearInterval(repeat)
      document.title = baseTitle
      note?.close()
    }
  }, [waiting, windowNo, jobId])

  return { prefs, permission, toggleSound, toggleNotify }
}
