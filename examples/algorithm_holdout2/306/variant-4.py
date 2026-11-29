import sys

MOD = 1_000_000_007


def offer(lengths, counts, used, length, count):
    if length > lengths[used]:
        lengths[used] = length
        counts[used] = count
    elif length == lengths[used]:
        counts[used] = (counts[used] + count) % MOD


def solve(first, second, quota):
    width = quota + 1
    end_lengths = [[-1] * width for _ in second]
    end_counts = [[0] * width for _ in second]
    for value in first:
        best_lengths = [-1] * width
        best_counts = [0] * width
        best_lengths[0], best_counts[0] = 0, 1
        odd = value % 2

        for j, other in enumerate(second):
            lengths, counts = end_lengths[j], end_counts[j]
            if other < value:
                for used, length in enumerate(lengths):
                    if length >= 0:
                        offer(best_lengths, best_counts, used, length, counts[used])
            if other == value:
                best = max(best_lengths)
                for used in range(odd, width):
                    previous = used - odd
                    length = best_lengths[previous]
                    if length == best:
                        offer(lengths, counts, used, length + 1, best_counts[previous])

    answer_length, answer_count = (0, 1) if quota == 0 else (-1, 0)
    for lengths, counts in zip(end_lengths, end_counts, strict=True):
        length = lengths[quota]
        if length > answer_length:
            answer_length, answer_count = length, counts[quota]
        elif length == answer_length and length >= 0:
            answer_count = (answer_count + counts[quota]) % MOD

    return answer_length, answer_count


def main():
    read = sys.stdin.buffer.readline
    _, _, quota = map(int, read().split())
    first = list(map(int, read().split()))
    second = list(map(int, read().split()))
    print(*solve(first, second, quota))


if __name__ == "__main__":
    main()
