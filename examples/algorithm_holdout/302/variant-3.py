def ranked_subsequence(text, rank):
    rows = [{} for _ in range(len(text) + 1)]
    ways = [1] * (len(text) + 1)
    next_position = {}
    for pos in range(len(text) - 1, -1, -1):
        next_position.setdefault(text[pos], pos)
        rows[pos] = next_position.copy()
        ways[pos] = 1 + sum(ways[i + 1] for i in next_position.values())

    if rank >= ways[0]:
        return "NONE"
    pos = 0
    prefix = []
    while pos < len(text):
        for letter, index in sorted(rows[pos].items()):
            volume = ways[index + 1]
            if rank > volume:
                rank -= volume
                continue
            prefix.append(letter)
            if rank == 1:
                return "".join(prefix)
            rank -= 1
            pos = index + 1
            break
        else:
            return "NONE"
    return "NONE"


if __name__ == "__main__":
    print(ranked_subsequence(input(), int(input())))
