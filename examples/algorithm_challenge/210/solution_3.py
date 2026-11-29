from collections import deque


def counts(patterns, messages):
    transitions = [{}]
    terminal = [0]
    failure = [0]
    for pattern in patterns:
        state = 0
        for char in pattern:
            if char not in transitions[state]:
                transitions[state][char] = len(transitions)
                transitions.append({})
                terminal.append(0)
                failure.append(0)
            state = transitions[state][char]
        terminal[state] += 1
    queue = deque(transitions[0].values())
    while queue:
        state = queue.popleft()
        terminal[state] += terminal[failure[state]]
        for char, child in transitions[state].items():
            ancestor = failure[state]
            while ancestor and char not in transitions[ancestor]:
                ancestor = failure[ancestor]
            failure[child] = transitions[ancestor].get(char, 0)
            queue.append(child)
    for text in messages:
        state = answer = 0
        for char in text:
            while state and char not in transitions[state]:
                state = failure[state]
            state = transitions[state].get(char, 0)
            answer += terminal[state]
            if terminal[state]:
                state = 0
        yield answer


if __name__ == "__main__":
    n, q = map(int, input().split())
    patterns = [input() for _ in range(n)]
    for answer in counts(patterns, (input() for _ in range(q))):
        print(answer)
