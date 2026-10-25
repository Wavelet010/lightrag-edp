import { useCallback, useEffect, useState } from 'react'
import { DownloadIcon, FileUpIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import {
  exportGraphJson,
  getOntologyProfile,
  importOntologyProfile,
  type OntologyProfileStatus
} from '@/api/lightrag'
import Button from '@/components/ui/Button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger
} from '@/components/ui/Dialog'
import { errorMessage } from '@/lib/utils'

const OntologyControl = () => {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [ontology, setOntology] = useState<File | null>(null)
  const [shapes, setShapes] = useState<File | null>(null)
  const [status, setStatus] = useState<OntologyProfileStatus>({ active: false })
  const [isLoading, setIsLoading] = useState(false)
  const [isExporting, setIsExporting] = useState(false)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    getOntologyProfile()
      .then((nextStatus) => {
        if (!cancelled) setStatus(nextStatus)
      })
      .catch((error) => {
        if (!cancelled) {
          toast.error(t('documentPanel.ontology.statusFailed'), {
            description: errorMessage(error)
          })
        }
      })
    return () => {
      cancelled = true
    }
  }, [open, t])

  const handleImport = useCallback(async () => {
    if (!ontology || !shapes) return
    setIsLoading(true)
    try {
      const nextStatus = await importOntologyProfile(ontology, shapes)
      setStatus(nextStatus)
      setOntology(null)
      setShapes(null)
      toast.success(t('documentPanel.ontology.importSuccess'))
    } catch (error) {
      toast.error(t('documentPanel.ontology.importFailed'), {
        description: errorMessage(error)
      })
    } finally {
      setIsLoading(false)
    }
  }, [ontology, shapes, t])

  const handleExport = useCallback(async () => {
    setIsExporting(true)
    try {
      const { blob, filename } = await exportGraphJson()
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
      toast.success(t('documentPanel.ontology.exportSuccess'))
    } catch (error) {
      toast.error(t('documentPanel.ontology.exportFailed'), {
        description: errorMessage(error)
      })
    } finally {
      setIsExporting(false)
    }
  }, [t])

  return (
    <>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogTrigger asChild>
          <Button
            variant="outline"
            tooltip={t('documentPanel.ontology.importTooltip')}
            side="bottom"
            size="sm"
          >
            <FileUpIcon /> {t('documentPanel.ontology.button')}
          </Button>
        </DialogTrigger>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('documentPanel.ontology.title')}</DialogTitle>
            <DialogDescription>
              {t('documentPanel.ontology.description')}
            </DialogDescription>
          </DialogHeader>

          {status.active && (
            <div className="bg-muted rounded-md p-3 text-sm">
              <p className="font-medium">{t('documentPanel.ontology.active')}</p>
              <p className="text-muted-foreground mt-1">
                {t('documentPanel.ontology.summary', {
                  classes: status.stats?.classCount ?? 0,
                  relations: status.stats?.relationCount ?? 0,
                  constraints: status.stats?.constraintCount ?? 0
                })}
              </p>
            </div>
          )}

          <label className="grid gap-2 text-sm font-medium">
            {t('documentPanel.ontology.ontologyFile')}
            <input
              className="file:bg-primary file:text-primary-foreground border-input bg-background rounded-md border px-3 py-2 text-sm file:mr-3 file:rounded file:border-0 file:px-2 file:py-1"
              type="file"
              accept=".ttl,.turtle,text/turtle"
              onChange={(event) => setOntology(event.target.files?.[0] ?? null)}
            />
          </label>
          <label className="grid gap-2 text-sm font-medium">
            {t('documentPanel.ontology.shapesFile')}
            <input
              className="file:bg-primary file:text-primary-foreground border-input bg-background rounded-md border px-3 py-2 text-sm file:mr-3 file:rounded file:border-0 file:px-2 file:py-1"
              type="file"
              accept=".ttl,.turtle,text/turtle"
              onChange={(event) => setShapes(event.target.files?.[0] ?? null)}
            />
          </label>

          <DialogFooter>
            <Button onClick={handleImport} disabled={!ontology || !shapes || isLoading}>
              {isLoading
                ? t('documentPanel.ontology.importing')
                : t('documentPanel.ontology.import')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Button
        variant="outline"
        onClick={handleExport}
        disabled={isExporting}
        tooltip={t('documentPanel.ontology.exportTooltip')}
        side="bottom"
        size="sm"
      >
        <DownloadIcon /> {t('documentPanel.ontology.exportButton')}
      </Button>
    </>
  )
}

export default OntologyControl
