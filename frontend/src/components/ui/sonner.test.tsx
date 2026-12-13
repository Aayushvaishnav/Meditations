// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { THEMES, useUi } from "@/stores/ui"
import { Toaster } from "./sonner"

const sonnerProps = vi.hoisted(() => ({ lastTheme: undefined as string | undefined }))

vi.mock("sonner", () => ({
  Toaster: ({ theme }: { theme?: string }) => {
    sonnerProps.lastTheme = theme
    return <div data-testid="sonner" data-theme={theme} />
  },
}))

afterEach(() => {
  cleanup()
  sonnerProps.lastTheme = undefined
  useUi.setState(useUi.getInitialState())
  localStorage.clear()
})

describe("Toaster theme integration", () => {
  it.each(THEMES)("maps $id theme to dark/light for sonner", ({ id, dark }) => {
    useUi.setState({ theme: id })
    render(<Toaster />)
    expect(sonnerProps.lastTheme).toBe(dark ? "dark" : "light")
  })
})
