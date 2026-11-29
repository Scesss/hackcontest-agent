def shortest_period(text):
    prefix = [0] * len(text)
    for index in range(1, len(text)):
        length = prefix[index - 1]
        while length and text[index] != text[length]:
            length = prefix[length - 1]
        if text[index] == text[length]:
            length += 1
        prefix[index] = length
    return len(text) - prefix[-1]


if __name__ == "__main__":
    print(shortest_period(input().strip()))
