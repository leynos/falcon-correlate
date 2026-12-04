Feature: Published documentation examples
  A newcomer copies an example from the README or the user's guide and
  expects it to run, confirm its own outcome, and print what the document
  shows.

  Scenario Outline: A newcomer's first example runs as published
    Given the published example "<example>"
    When I run it in a fresh interpreter
    Then it exits successfully

    Examples:
      | example                 |
      | readme-quick-start      |
      | guide-first-app         |
      | guide-celery-round-trip |

  Scenario Outline: A logging example prints its documented output
    Given the published example "<example>"
    When I run it in a fresh interpreter
    Then it exits successfully
    And it prints the output published as "<example>-output"

    Examples:
      | example              |
      | guide-logging        |
      | guide-safe-rendering |
