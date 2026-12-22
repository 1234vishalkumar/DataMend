import { describe, expect, it } from 'vitest'
import { formatBytes, formatCompact, scoreBadgeClass } from '@/lib/utils'

describe('DataMend formatters', () => {
  it('formats bytes cleanly', () => {
    expect(formatBytes(0)).toBe('0 B')
    expect(formatBytes(1024)).toBe('1.0 KB')
    expect(formatBytes(1048576)).toBe('1.0 MB')
  })

  it('formats compact numbers', () => {
    expect(formatCompact(1500)).toBe('1.5K')
    expect(formatCompact(null)).toBe('—')
  })

  it('returns correct score badge classes', () => {
    expect(scoreBadgeClass(92)).toContain('emerald')
    expect(scoreBadgeClass(72)).toContain('amber')
    expect(scoreBadgeClass(40)).toContain('rose')
  })
})
