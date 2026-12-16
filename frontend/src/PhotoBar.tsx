import { useEffect, useRef } from "react";
import PhotoThumbnail from "./PhotoThumbnail.tsx";
import { needsReviewBox, saveLabel, type Photo } from "./photos.ts";

const statusLabel = {
  waiting: "대기 중",
  scanning: "검사 중",
  ready: "검사 완료",
  failed: "검사 실패",
};

function PhotoStatus({ photo }: { photo: Photo }) {
  const review =
    photo.status === "ready" &&
    (photo.review.length > 0 || photo.boxes.some(needsReviewBox));
  const saved = saveLabel(photo);
  return (
    <small>
      {review && <span className="review-needed">확인 필요</span>}
      {review && saved && " · "}
      {saved ? (
        <span
          className={saved === "저장 완료" ? "saved" : "modified"}
          title="가장 최근에 다운로드를 요청한 사진 기준입니다."
        >
          {saved}
        </span>
      ) : (
        !review && (
          <span className={photo.status}>{statusLabel[photo.status]}</span>
        )
      )}
    </small>
  );
}

export default function PhotoBar({
  photos,
  active,
  onSelect,
  onAdd,
  onRemove,
  exporting,
  onArchive,
  canArchive,
  zipProgress,
}: {
  photos: Photo[];
  active: Photo;
  onSelect: (id: number) => void;
  onAdd: () => void;
  onRemove: (id: number) => void;
  exporting: boolean;
  onArchive?: () => void;
  canArchive: boolean;
  zipProgress: number | null;
}) {
  const current = useRef<HTMLDivElement>(null);
  useEffect(() => {
    current.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [active.id]);

  const completed = photos.filter((p) => p.status === "ready").length;
  const failed = photos.filter((p) => p.status === "failed").length;
  return (
    <nav className="photo-bar" aria-label="선택한 사진">
      <div className="photo-count" role="status">
        <span>
          검사 완료 {completed}/{photos.length}
        </span>
        <progress
          aria-label="사진 검사"
          value={completed}
          max={photos.length}
        />
        {failed > 0 && (
          <small className="failed">실패 {failed}장 · 재시도 또는 닫기</small>
        )}
      </div>
      <div className="photo-list">
        {photos.map((photo, index) => (
          <div
            key={photo.id}
            className="photo-card"
            ref={active === photo ? current : null}
          >
            <button
              className="photo-select"
              aria-current={active === photo ? "true" : undefined}
              title={photo.file.name}
              onClick={() => onSelect(photo.id)}
            >
              {photo.status === "ready" ? (
                <PhotoThumbnail photo={photo} />
              ) : (
                <span className="photo-thumb" aria-hidden="true">
                  {index + 1}
                </span>
              )}
              <span className="photo-details">
                <span className="photo-name">
                  {index + 1}. {photo.file.name}
                </span>
                <PhotoStatus photo={photo} />
              </span>
            </button>
            <button
              className="icon-button"
              aria-label={`${index + 1}번 사진 닫기`}
              title={`${photo.file.name} 닫기`}
              disabled={exporting}
              onClick={() => onRemove(photo.id)}
            >
              ×
            </button>
          </div>
        ))}
      </div>
      <button
        className="button small"
        disabled={zipProgress !== null}
        onClick={onAdd}
      >
        + 사진 추가
      </button>
      {onArchive && (
        <button
          className="button small"
          disabled={!canArchive}
          title="모든 사진의 검사가 끝나면 각 사진의 가림 설정대로 저장합니다."
          onClick={onArchive}
        >
          {zipProgress === null
            ? "전체 저장 (ZIP)"
            : `ZIP 생성 중 ${zipProgress}/${photos.length}`}
        </button>
      )}
    </nav>
  );
}
