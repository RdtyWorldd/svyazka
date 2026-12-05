import { AudioOutlined, DownloadOutlined, FileOutlined, LoadingOutlined, VideoCameraOutlined } from '@ant-design/icons'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Button, Drawer, Image, Tabs } from 'antd'
import { useEffect, useRef, useState } from 'react'

import { api, ApiError, attachmentBlob, type Attachment } from './api'
import { Loading, Placeholder, RequestError } from './ui'

const categories = [
  { key: 'photo', label: 'Фото' },
  { key: 'video', label: 'Видео' },
  { key: 'audio', label: 'Аудио' },
  { key: 'document', label: 'Документы' },
] as const

interface AttachmentProps {
  attachment: Attachment
  token: string
}

function AttachmentPhoto({ attachment, token }: AttachmentProps) {
  const placeholder = useRef<HTMLDivElement>(null)
  const [visible, setVisible] = useState(false)
  const [source, setSource] = useState<string>()
  const [failed, setFailed] = useState(false)
  const photo = useQuery({
    queryKey: ['attachment-photo', attachment.url],
    queryFn: ({ signal }) => attachmentBlob(attachment.url, token, signal),
    enabled: visible,
    staleTime: Infinity,
    gcTime: 0,
  })

  useEffect(() => {
    const node = placeholder.current
    if (!node || visible) return
    if (!window.IntersectionObserver) {
      setVisible(true)
      return
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) setVisible(true)
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [visible])

  useEffect(() => {
    if (!photo.data) return
    const url = URL.createObjectURL(photo.data)
    setSource(url)
    return () => URL.revokeObjectURL(url)
  }, [photo.data])

  return (
    <div ref={placeholder} className="attachment-photo">
      {photo.isError || failed ? (
        <div className="attachment-photo-error">
          <span>Не удалось открыть «{attachment.file_name}»</span>
          <Button size="small" onClick={() => { setFailed(false); void photo.refetch() }}>Повторить</Button>
        </div>
      ) : source ? (
        <Image width="100%" alt={attachment.file_name} src={source} onError={() => setFailed(true)} />
      ) : (
        <div className="attachment-photo-loading" aria-hidden="true">{photo.isFetching && <LoadingOutlined />}</div>
      )}
    </div>
  )
}

function AttachmentFile({ attachment, token }: AttachmentProps) {
  const Icon = attachment.type === 'video' ? VideoCameraOutlined : attachment.type === 'audio' ? AudioOutlined : FileOutlined
  const download = useMutation({
    mutationFn: () => attachmentBlob(attachment.download_url ?? attachment.url, token),
    onSuccess: (file) => {
      const url = URL.createObjectURL(file)
      const link = document.createElement('a')
      link.href = url
      link.download = attachment.file_name
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    },
  })
  return (
    <div className="attachment-file-entry">
      <button
        type="button"
        className="attachment-file"
        aria-label={`Скачать ${attachment.file_name}`}
        disabled={download.isPending}
        onClick={() => download.mutate()}
      >
        <Icon aria-hidden="true" />
        <span>{attachment.file_name}</span>
        {download.isPending ? <LoadingOutlined aria-hidden="true" /> : <DownloadOutlined aria-hidden="true" />}
      </button>
      {download.isError && <RequestError error={download.error} />}
    </div>
  )
}

export function MessageAttachments({ attachments, token }: { attachments: Attachment[]; token: string }) {
  const photos = attachments.filter(({ type }) => type === 'photo')
  const files = attachments.filter(({ type }) => type !== 'photo')

  return (
    <div className="message-attachments">
      {photos.length > 0 && (
        <div className="message-photos">
          {photos.map((attachment) => <AttachmentPhoto key={attachment.id} attachment={attachment} token={token} />)}
        </div>
      )}
      {files.map((attachment) => <AttachmentFile key={attachment.id} attachment={attachment} token={token} />)}
    </div>
  )
}

export function ConversationAttachments({ token, kind, id, onClose }: {
  token: string
  kind: 'chats' | 'discussions'
  id: number
  onClose: () => void
}) {
  const attachments = useQuery({
    queryKey: ['attachments', kind, id],
    queryFn: ({ signal }) => api<Attachment[]>(`/${kind}/${id}/attachments`, { token, signal }),
    refetchInterval: 15_000,
  })
  const denied = attachments.error instanceof ApiError && [401, 403, 404].includes(attachments.error.status)
  const files = denied ? undefined : attachments.data
  const defaultCategory = categories.find(({ key }) => files?.some(({ type }) => type === key))?.key

  return (
    <Drawer title="Вложения" open onClose={onClose} size="min(32rem, 100vw)">
      {attachments.isPending && <Loading />}
      {attachments.isError && <RequestError error={attachments.error} retry={() => void attachments.refetch()} />}
      {files?.length === 0 && <Placeholder>Вложений пока нет</Placeholder>}
      {files && files.length > 0 && (
        <Tabs
          defaultActiveKey={defaultCategory}
          tabBarGutter={16}
          items={categories.map(({ key, label }) => {
            const matching = files.filter(({ type }) => type === key)
            return {
              key,
              label,
              children: matching.length ? (
                <div className={key === 'photo' ? 'attachment-gallery-photos' : 'attachment-gallery-files'}>
                  {matching.map((attachment) => key === 'photo'
                    ? <AttachmentPhoto key={attachment.id} attachment={attachment} token={token} />
                    : <AttachmentFile key={attachment.id} attachment={attachment} token={token} />)}
                </div>
              ) : <Placeholder>В этой категории пока нет файлов</Placeholder>,
            }
          })}
        />
      )}
    </Drawer>
  )
}
