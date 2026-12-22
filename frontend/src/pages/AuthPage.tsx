import React, { useState } from 'react'
import { Eye, EyeOff, ShieldCheck, Sparkles, TrendingUp, Wand2 } from 'lucide-react'
import { useApp } from '@/store/AppContext'
import { Button, Input } from '@/components/ui'

export function AuthPage() {
  const { login, register } = useApp()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      if (mode === 'login') await login(email, password)
      else await register(fullName, email, password)
    } catch (err: any) {
      setError(err.message || 'Authentication failed')
    } finally {
      setLoading(false)
    }
  }

  const fillDemo = () => {
    setMode('login')
    setEmail('demo@datamend.io')
    setPassword('DataMend2026!')
    setError(null)
  }

  return (
    <div className="min-h-screen grid lg:grid-cols-2 bg-background">
      {/* Left branding panel */}
      <div className="hidden lg:flex flex-col justify-between p-12 bg-gradient-to-br from-slate-950 via-blue-950 to-indigo-950 text-white relative overflow-hidden">
        <div className="flex items-center gap-3 z-10">
          <div className="h-10 w-10 rounded-xl bg-blue-500/20 border border-blue-400/30 flex items-center justify-center">
            <Sparkles className="h-5 w-5 text-blue-300" />
          </div>
          <div>
            <div className="font-bold text-lg tracking-tight">DataMend</div>
            <div className="text-xs text-blue-200/70">Intelligent Data Preparation &amp; BI</div>
          </div>
        </div>

        <div className="space-y-6 max-w-md z-10">
          <h1 className="text-4xl font-bold leading-tight tracking-tight">
            Clean, validate, analyze, and visualize real data — in one unified studio.
          </h1>
          <p className="text-blue-100/75 text-sm leading-relaxed">
            Combine automated data quality engineering, Power Query-style pipelines, DuckDB SQL analytics, statistical EDA, and interactive Power BI-style dashboards backed by immutable Parquet snapshots.
          </p>
          <div className="grid grid-cols-1 gap-3 pt-2">
            {[
              { icon: Wand2, title: 'Automated Cleaning & Recipes', desc: 'Before/after previews, undo/redo, and reproducible pipelines' },
              { icon: ShieldCheck, title: '6-Dimension Quality Engine', desc: 'Configurable rules, PII discovery, and schema drift alerts' },
              { icon: TrendingUp, title: 'Live ECharts & DuckDB SQL', desc: 'Real aggregations, cross-filtered dashboards, and read-only SQL' },
            ].map(({ icon: Icon, title, desc }) => (
              <div key={title} className="flex items-start gap-3 p-3 rounded-xl bg-white/5 border border-white/10">
                <Icon className="h-5 w-5 text-blue-300 shrink-0 mt-0.5" />
                <div>
                  <div className="text-sm font-semibold">{title}</div>
                  <div className="text-xs text-blue-200/70">{desc}</div>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="text-xs text-blue-200/50 z-10">
          FastAPI · DuckDB · Polars · Pandas · SciPy · Apache ECharts · React
        </div>
      </div>

      {/* Right form */}
      <div className="flex items-center justify-center p-6 sm:p-12">
        <div className="w-full max-w-sm space-y-6">
          <div className="space-y-1.5">
            <h2 className="text-2xl font-bold tracking-tight">
              {mode === 'login' ? 'Sign in to DataMend' : 'Create your workspace'}
            </h2>
            <p className="text-sm text-muted-foreground">
              {mode === 'login'
                ? 'Access your datasets, cleaning pipelines, and dashboards.'
                : 'Start preparing and analyzing real datasets in seconds.'}
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === 'register' && (
              <div className="space-y-1.5">
                <label className="text-xs font-medium">Full name</label>
                <Input value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Alex Morgan" required />
              </div>
            )}
            <div className="space-y-1.5">
              <label className="text-xs font-medium">Email</label>
              <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" required />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium">Password</label>
              <div className="relative">
                <Input
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  minLength={8}
                  required
                  className="pr-10"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  title={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {error && (
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-300">
                {error}
              </div>
            )}

            <Button type="submit" className="w-full h-10" loading={loading}>
              {mode === 'login' ? 'Sign in' : 'Create account'}
            </Button>
          </form>

          {mode === 'login' && (
            <div className="rounded-lg border border-border bg-muted/40 p-3 flex items-center justify-between gap-2">
              <div className="text-xs">
                <div className="font-medium">Demo workspace</div>
                <div className="text-muted-foreground font-mono text-[11px]">demo@datamend.io</div>
              </div>
              <Button variant="outline" size="sm" type="button" onClick={fillDemo}>
                Fill Demo Login
              </Button>
            </div>
          )}

          <div className="text-center text-xs text-muted-foreground">
            {mode === 'login' ? (
              <>
                New to DataMend?{' '}
                <button className="text-primary font-medium hover:underline" onClick={() => setMode('register')}>
                  Create an account
                </button>
              </>
            ) : (
              <>
                Already have an account?{' '}
                <button className="text-primary font-medium hover:underline" onClick={() => setMode('login')}>
                  Sign in
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
