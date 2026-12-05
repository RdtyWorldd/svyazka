import { AudioOutlined, DownloadOutlined, FileOutlined, VideoCameraOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Button, Drawer, Image, Tabs } from 'antd'
import { useState } from 'react'

import { api, ApiError, type Attachment } from './api'
import { Loading, Placeholder, RequestError } from './ui'

const categories = [
  { key: 'photo', label: 'Фото' },
  { key: 'video', label: 'Видео' },
  { key: 'audio', label: 'Аудио' },
  { key: 'document', label: 'Документы' },
] as const

function AttachmentPhoto({ attachment }: { attachment: Attachment }) {
  const [source, setSource] = useState(attachment.url)
  const [previewSource, setPreviewSource] = useState<string>()
  const [failed, setFailed] = useState(false)

  if (failed) {
    return (
      <div className="attachment-photo-error">
        <span>Не удалось открыть «{attachment.file_name}»</span>
        <Button size="small" onClick={() => { setSource(attachment.url); setFailed(false) }}>Повторить</Button>
      </div>
    )
  }

  return (
    <Image
      width="100%"
      alt={attachment.file_name}
      src={source}
      loading="lazy"
      preview={{
        src: previewSource ?? source,
        onOpenChange: (open) => setPreviewSource(open ? attachment.url : undefined),
      }}
      onError={() => {
        // Keep a working image URL across history refreshes. Retry with a newer signed URL if one is available.
        if (source !== attachment.url) setSource(attachment.url)
        else setFailed(true)
      }}
    />
  )
}

function AttachmentFile({ attachment }: { attachment: Attachment }) {
  const Icon = attachment.type === 'video' ? VideoCameraOutlined : attachment.type === 'audio' ? AudioOutlined : FileOutlined

  return (
    <a
      className="attachment-file"
      href={attachment.download_url ?? attachment.url}
      download={attachment.file_name}
      target={attachment.download_url ? undefined : '_blank'}
      rel="noopener noreferrer"
      aria-label={`Скачать ${attachment.file_name}`}
    >
      <Icon aria-hidden="true" />
      <span>{attachment.file_name}</span>
      <DownloadOutlined aria-hidden="true" />
    </a>
  )
}

export function MessageAttachments({ attachments }: { attachments: Attachment[] }) {
  const photos = attachments.filter(({ type }) => type === 'photo')
  const files = attachments.filter(({ type }) => type !== 'photo')

  return (
    <div className="message-attachments">
      {photos.length > 0 && (
        <div className="message-photos">
          {photos.map((attachment) => <AttachmentPhoto key={attachment.id} attachment={attachment} />)}
        </div>
      )}
      {files.map((attachment) => <AttachmentFile key={attachment.id} attachment={attachment} />)}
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
                    ? <AttachmentPhoto key={attachment.id} attachment={attachment} />
                    : <AttachmentFile key={attachment.id} attachment={attachment} />)}
                </div>
              ) : <Placeholder>В этой категории пока нет файлов</Placeholder>,
            }
          })}
        />
      )}
    </Drawer>
  )
}
