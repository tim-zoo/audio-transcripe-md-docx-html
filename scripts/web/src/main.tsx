import { StrictMode, useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import { Moon, Palette, Sun } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Transcript } from "./transcript"
import type { Recording } from "./speakers"
import "./index.css"

type Theme = "light" | "dark" | "teal"
type Document = {
  title: string
  subtitle: string
  summaryTitle: string
  summaryHtml: string
  transcriptTitle: string
  transcriptIntro: string[]
  recordings: Recording[]
  initialTheme: Theme
}

const source = document.getElementById("recording-data")
const data: Document = JSON.parse(source?.textContent ?? "null")
const themeKey = "audio-transcribe:v1:theme"

function isTheme(value: string | null): value is Theme {
  return value === "light" || value === "dark" || value === "teal"
}

function loadTheme(): Theme {
  try {
    const saved = localStorage.getItem(themeKey)
    if (isTheme(saved)) return saved
  } catch {}
  return data.initialTheme
}

const themes = [
  { value: "light", label: "浅色", Icon: Sun },
  { value: "dark", label: "深色", Icon: Moon },
  { value: "teal", label: "青绿", Icon: Palette },
] as const

function ThemeMenu() {
  const [theme, setTheme] = useState(loadTheme)
  useEffect(() => {
    const root = document.documentElement
    root.dataset.theme = theme
    root.classList.toggle("dark", theme === "dark")
    try {
      localStorage.setItem(themeKey, theme)
    } catch {}
  }, [theme])

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="icon" className="size-9" aria-label="切换主题" title="切换主题">
          <Palette aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuRadioGroup value={theme} onValueChange={(value) => { if (isTheme(value)) setTheme(value) }}>
          {themes.map(({ value, label, Icon }) => (
            <DropdownMenuRadioItem key={value} value={value}><Icon aria-hidden="true" />{label}</DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function App() {
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <nav aria-label="文档导航" className="topbar-nav">
            <a href="#summary">摘要</a>
            <a href="#transcript">转录</a>
          </nav>
          <ThemeMenu />
        </div>
      </header>
      <main className="document">
        <div className="document-header">
          <h1>{data.title}</h1>
          {data.subtitle && <p>{data.subtitle}</p>}
        </div>
        <section id="summary" aria-labelledby="summary-heading" className="summary panel">
          <h2 id="summary-heading">{data.summaryTitle}</h2>
          <div className="summary-body" dangerouslySetInnerHTML={{ __html: data.summaryHtml }} />
        </section>
        <section id="transcript" aria-labelledby="transcript-heading" className="transcript">
          <h2 id="transcript-heading">{data.transcriptTitle}</h2>
          {data.transcriptIntro.map((note, index) => <p className="recording-note" key={index}>{note}</p>)}
          {data.recordings.length > 1 && (
            <nav className="recording-nav" aria-label="跳转到录音">
              {data.recordings.map((recording) => (
                <a key={recording.id} href={"#" + recording.id}>{recording.title}</a>
              ))}
            </nav>
          )}
          {data.recordings.map((recording) => (
            <section className="panel recording" key={recording.id} id={recording.id} data-recording={recording.id}
              aria-labelledby={recording.id + "-heading"}>
              <div className="recording-header">
                <h3 id={recording.id + "-heading"}>{recording.title}</h3>
                {recording.notes.map((note, index) => <p className="recording-note" key={index}>{note}</p>)}
              </div>
              <Transcript recording={recording} />
            </section>
          ))}
        </section>
      </main>
    </>
  )
}

if (data?.title) {
  document.title = data.title
  createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>)
}
