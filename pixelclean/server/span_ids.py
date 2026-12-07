"""탐지 박스에 id·span_id를 붙인다(계약 2절). 박스는 blocks.backmap이 만든 그대로 두고 번호만 매긴다 — 가림 결과는 바뀌지 않는다.

- `id`: 응답 안에서 박스마다 하나씩 `b0`, `b1`, … (응답 순서 그대로)
- `span_id`: 한 값에서 나온 박스는 같은 `s<n>`. 프론트는 이 단위로 켜고 끈다 — 줄바꿈된 JWT를 다시 켤 때 한 줄만 켜져
  나머지가 그대로 내보내지는 사고를 막는다. 같은 span_id로 묶이는 것:
  - 같은 스팬에서 나온 줄 박스들
  - 서로 겹치는 개인 키 박스: 개인 키는 줄 박스에 줄 사이 틈을 덮는 영역 박스가 겹쳐 오고(rules-v3.13), 블록이 나뉜 PEM은
    영역 박스가 여러 스팬을 잇는다. 계약 1.3이 프론트에 맡겼던 "겹치는 private_key 박스는 한 덩어리" 규칙을 서버가 대신한다.
  - 스팬에서 바로 나오지 않은 박스(영역 박스 등)는 겹치는 같은 타입 박스와 묶는다.

blocks/는 동결 경로라 손대지 않는다. 공개 함수(spans_to_boxes·span_to_boxes)만 불러 어느 박스가 어느 스팬에서 왔는지 맞춘다.
"""
from __future__ import annotations

from pixelclean.blocks.backmap import span_to_boxes, spans_to_boxes
from pixelclean.schema import Block, DetectedBox, Span

JOIN_ON_OVERLAP = frozenset({"private_key"})


def _key(box: DetectedBox) -> str:
    return box.model_dump_json(exclude={"id", "span_id"})


def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    return min(ax + aw, bx + bw) > max(ax, bx) and min(ay + ah, by + bh) > max(ay, by)


def _overlapping_pairs(boxes: list[DetectedBox], loose: set[int]):
    """서로 겹쳐서 묶을 같은 타입 박스 짝: JOIN_ON_OVERLAP 타입은 전부, 그 밖의 타입은 한쪽이 스팬에서 바로 나오지 않은 박스(loose)일 때.
    위쪽 좌표 순으로 세워 세로로 겹칠 수 있는 이웃만 본다 — 모든 짝을 보면 긴 PEM(1000줄, 박스 2000개)에서 1초 넘게 걸렸다."""
    by_type: dict[str, list[int]] = {}
    for j, box in enumerate(boxes):
        by_type.setdefault(box.type, []).append(j)
    for typ, idx in by_type.items():
        every = typ in JOIN_ON_OVERLAP
        if not every and loose.isdisjoint(idx):
            continue
        idx.sort(key=lambda j: boxes[j].box[1])
        for n, a in enumerate(idx):
            bottom = boxes[a].box[1] + boxes[a].box[3]
            for m in range(n + 1, len(idx)):
                b = idx[m]
                if boxes[b].box[1] >= bottom:   # 이 뒤는 전부 a보다 아래에서 시작한다
                    break
                if (every or a in loose or b in loose) and _overlaps(boxes[a].box, boxes[b].box):
                    yield a, b


def boxes_with_ids(blocks: list[Block], spans: list[Span],
                   image_size: tuple[int, int] | None = None) -> list[DetectedBox]:
    """spans_to_boxes와 같은 박스·같은 순서에 id·span_id만 채운다."""
    boxes = spans_to_boxes(blocks, spans, image_size)
    owners: dict[str, list[int]] = {}
    for i, span in enumerate(spans):
        for box in span_to_boxes(blocks[span.block], span, image_size):
            owners.setdefault(_key(box), []).append(i)

    parent = list(range(len(boxes)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        parent[find(a)] = find(b)

    first_box_of_span: dict[int, int] = {}
    unowned: list[int] = []
    for j, box in enumerate(boxes):
        queue = owners.get(_key(box))
        if queue:
            span = queue.pop(0)
            if span in first_box_of_span:
                union(j, first_box_of_span[span])
            else:
                first_box_of_span[span] = j
        else:
            unowned.append(j)

    for a, b in _overlapping_pairs(boxes, set(unowned)):
        union(a, b)

    names: dict[int, str] = {}
    return [box.model_copy(update={"id": f"b{j}", "span_id": names.setdefault(find(j), f"s{len(names)}")})
            for j, box in enumerate(boxes)]
