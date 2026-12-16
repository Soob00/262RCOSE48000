import { useEffect, useRef } from "react";
import type { Photo } from "./photos.ts";

function needsReview(p: Photo) {
  return (
    p.status === "ready" &&
    (p.review.length > 0 || p.boxes.some((b) => b.reason === "needs_review"))
  );
}

const statusLabel = {
  waiting: "대기 중",
  scanning: "검사 중",
  ready: "완료",
  failed: "검사 실패",
};

export default function PhotoBar({
  photos,
  active,
  onSelect,
  onAdd,
  onRemove,
}: {
  photos: Photo[];
  active: Photo;
  onSelect: (id: number) => void;
  onAdd: () => void;
  onRemove: () => void;
}) {
  const current = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    current.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [active.id]);

  return (
    <nav className="photo-bar" aria-label="선택한 사진">
      <span className="photo-count">
        {photos.indexOf(active) + 1} / {photos.length}
      </span>
      <div className="photo-list">
        {photos.map((photo, index) => (
          <button
            key={photo.id}
            ref={active === photo ? current : null}
            aria-current={active === photo ? "true" : undefined}
            title={photo.file.name}
            onClick={() => onSelect(photo.id)}
          >
            <span className="photo-name">
              {index + 1}. {photo.file.name}
            </span>
            <small
              className={needsReview(photo) ? "review-needed" : photo.status}
            >
              {needsReview(photo) ? "확인 필요" : statusLabel[photo.status]}
            </small>
          </button>
        ))}
      </div>
      <button className="button small" onClick={onAdd}>
        + 사진 추가
      </button>
      <button
        className="icon-button"
        aria-label="현재 사진 닫기"
        title="현재 사진 닫기"
        onClick={onRemove}
      >
        ×
      </button>
    </nav>
  );
}
