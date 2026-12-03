"""설계 단계 이름 (도면 · 그림 제목). 치수 최적화(dimopt)가 후보를 정밀 계산하는 동안만 OPTIMIZED = True → '최적 설계'."""
OPTIMIZED = False


def name(initial):
    return "최적 설계" if OPTIMIZED else initial
