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
import { controlButtonVariant } from '@/lib/constants'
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
        if (!cancelled) toast.error(t('graphPanel.sideBar.ontology.statusFailed'), {
          description: errorMessage(error)
        })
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
      toast.success(t('graphPanel.sideBar.ontology.importSuccess'))
    } catch (error) {
      toast.error(t('graphPanel.sideBar.ontology.importFailed'), {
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
      toast.success(t('graphPanel.sideBar.ontology.exportSuccess'))
    } catch (error) {
      toast.error(t('graphPanel.sideBar.ontology.exportFailed'), {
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
            variant={controlButtonVariant}
            tooltip={t('graphPanel.sideBar.ontology.importTooltip')}
            size="icon"
          >
            <FileUpIcon />
          </Button>
        </DialogTrigger>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('graphPanel.sideBar.ontology.title')}</DialogTitle>
            <DialogDescription>
              {t('graphPanel.sideBar.ontology.description')}
            </DialogDescription>
          </DialogHeader>

          {status.active && (
            <div className="bg-muted rounded-md p-3 text-sm">
              <p className="font-medium">{t('graphPanel.sideBar.ontology.active')}</p>
              <p className="text-muted-foreground mt-1">
                {t('graphPanel.sideBar.ontology.summary', {
                  classes: status.stats?.classCount ?? 0,
                  relations: status.stats?.relationCount ?? 0,
                  constraints: status.stats?.constraintCount ?? 0
                })}
              </p>
            </div>
          )}

          <label className="grid gap-2 text-sm font-medium">
            {t('graphPanel.sideBar.ontology.ontologyFile')}
            <input
              className="file:bg-primary file:text-primary-foreground border-input bg-background rounded-md border px-3 py-2 text-sm file:mr-3 file:rounded file:border-0 file:px-2 file:py-1"
              type="file"
              accept=".ttl,.turtle,text/turtle"
              onChange={(event) => setOntology(event.target.files?.[0] ?? null)}
            />
          </label>
          <label className="grid gap-2 text-sm font-medium">
            {t('graphPanel.sideBar.ontology.shapesFile')}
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
                ? t('graphPanel.sideBar.ontology.importing')
                : t('graphPanel.sideBar.ontology.import')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Button
        variant={controlButtonVariant}
        onClick={handleExport}
        disabled={isExporting}
        tooltip={t('graphPanel.sideBar.ontology.exportTooltip')}
        size="icon"
      >
        <DownloadIcon />
      </Button>
    </>
  )
}

export default OntologyControl
