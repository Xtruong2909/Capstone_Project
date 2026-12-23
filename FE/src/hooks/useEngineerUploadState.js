import { useEffect, useMemo, useRef, useState } from 'react'
import { engineerService } from '../services/engineerService'
import { useEngineerJob, useEngineerMutation } from './useEngineerData'
import { useLanguage } from './useLanguage'
import { MAX_UPLOAD_SIZE_BYTES } from '../features/engineer/utils/engineerHelpers'

const PNEUMA_REGEX = /^\d{8}_d\d+_\d{4}_\d{4}\.csv$/i
const TUMDOT_REGEX = /^tumdot_muc_part_[1-9][0-9]*\.csv$/i
const SUPPORTED_EXT_REGEX = /\.(?:csv|tsv|parquet)$/i

function detectPreset(filename) {
  if (PNEUMA_REGEX.test(filename)) return 'pneuma'
  if (TUMDOT_REGEX.test(filename)) return 'tumdot'
  return 'generic'
}

function isSafeFilename(filename) {
  if (!filename || filename.length > 255) return false
  if (filename.includes('/') || filename.includes('\\') || filename.includes('..')) return false
  return SUPPORTED_EXT_REGEX.test(filename)
}

export function useEngineerUploadState() {
  const { t } = useLanguage()
  const [files, setFiles] = useState([])
  const [metadata, setMetadata] = useState({
    group_name: '',
    source: '',
    location_name: '',
    description: '',
    timezone: '',
    coordinate_system: '',
    sensor_id: '',
  })
  const [progress, setProgress] = useState(0)
  const [uploadPhase, setUploadPhase] = useState('preparing')
  const [result, setResult] = useState(null)
  const [validationError, setValidationError] = useState('')
  const mutation = useEngineerMutation()
  const job = useEngineerJob('upload', true)
  const pending = useRef(false)
  const mounted = useRef(true)
  const busy = mutation.busy || job.running

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  // File objects and in-flight requests belong to the workspace, not its upload route.
  // A page reload cannot preserve browser File objects; warn while bytes are in flight.
  useEffect(() => {
    if (!mutation.busy) return
    const beforeUnload = (event) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [mutation.busy])

  const analyzedFiles = useMemo(() => files.map((file) => {
    const preset = detectPreset(file.name)
    const error = !isSafeFilename(file.name)
      ? t('Supported formats: .csv, .tsv, .parquet (safe file name without path separators)')
      : file.size === 0 ? t('File is empty (0 bytes)')
        : file.size > MAX_UPLOAD_SIZE_BYTES ? t('File exceeds maximum upload size (2.5 GB)') : null
    return { file, name: file.name, size: file.size, preset, isValid: !error, error }
  }), [files, t])
  const invalidFilesCount = analyzedFiles.filter((item) => !item.isValid).length
  const totalValidBytes = analyzedFiles.filter((item) => item.isValid).reduce((sum, item) => sum + item.size, 0)
  const hasGenericFiles = analyzedFiles.some((item) => item.isValid && item.preset === 'generic')
  const locked = () => busy || pending.current
  const handleSelectFiles = (selected) => {
    if (locked()) return
    const incoming = Array.from(selected || [])
    if (!incoming.length) return
    const names = new Set(files.map((file) => file.name))
    const fresh = incoming.filter((file) => {
      if (names.has(file.name)) return false
      names.add(file.name)
      return true
    })
    setFiles((previous) => [...previous, ...fresh])
    setValidationError('')
    mutation.clear()
    setResult(null)
    job.track(null)
  }
  const handleRemoveFile = (index) => {
    if (locked()) return
    setFiles((previous) => previous.filter((_, position) => position !== index))
    setValidationError('')
  }
  const handleRemoveAllInvalid = () => {
    if (locked()) return
    setFiles((previous) => previous.filter((file) => isSafeFilename(file.name)
      && file.size > 0 && file.size <= MAX_UPLOAD_SIZE_BYTES))
    setValidationError('')
  }
  const handleClearAllFiles = () => {
    if (locked()) return
    setFiles([])
    setValidationError('')
  }
  const reset = () => {
    if (locked()) return
    setFiles([])
    setResult(null)
    setValidationError('')
    setProgress(0)
    mutation.clear()
    job.track(null)
  }
  const handleUploadSubmit = async (event) => {
    event.preventDefault()
    if (locked()) return
    if (!files.length) {
      setValidationError(t('Select at least one CSV, TSV, or Parquet trajectory file to upload.'))
      return
    }
    if (invalidFilesCount) {
      setValidationError(t('Please remove or fix all invalid files before uploading.'))
      return
    }
    pending.current = true
    setValidationError('')
    setResult(null)
    setProgress(0)
    setUploadPhase('preparing')
    job.track(null)
    try {
      await mutation.run(async () => {
        const payload = {
          files,
          ...metadata,
          upload_mode: hasGenericFiles ? 'generic' : 'auto',
        }
        const response = await engineerService.upload(payload, (event) => {
          if (!mounted.current) return
          setUploadPhase(event.phase || 'local')
          if (event.total) setProgress(Math.round((event.loaded * 100) / event.total))
        })
        if (!mounted.current) return
        if (response?.job_id) job.track(response)
        else setResult(response)
        setFiles([])
      }, undefined, '')
    } finally { pending.current = false }
  }
  return {
    files, metadata, setMetadata, progress, uploadPhase, validationError,
    mutation, job, busy, finalResult: result || job.data?.result,
    analyzedFiles, invalidFilesCount, totalValidBytes, hasGenericFiles,
    handleSelectFiles, handleRemoveFile, handleRemoveAllInvalid, handleClearAllFiles,
    handleUploadSubmit, reset,
  }
}
