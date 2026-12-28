@browser
Feature: Time series JavaScript plugin
  Temporal project layers are registered and their time windows can be explored.

  Scenario: Register only temporal layers with default options
    Given the project layers are
      """
      [
        {"id": "plain"},
        {"id": "disabled", "qtimeseries": false},
        {"id": "empty", "qtimeseries": null},
        {"id": "rain", "qtimeseries": {
          "start_date": "2024-01-01T00:00:00",
          "end_date": "2024-01-11T00:00:00", "field": "observed"
        }}
      ]
      """
    When the time series plugin starts
    Then the registered temporal layer is "rain" with unit "days" and multiplier 1
    And its step is 1 and its field is "observed"
    And its date range has 9 intervals
    And the time series sidebar is available
    And plugin loading has finished

  Scenario Outline: Convert QGIS temporal units
    Given a temporal layer with unit "<qgis>" and step 2
    When the time series plugin starts
    Then the registered temporal layer is "rain" with unit "<moment>" and multiplier <multiplier>
    And its step is 2 and its field is "observed"

    Examples:
      | qgis | moment       | multiplier |
      | c    | years        | 100        |
      | dec  | years        | 10         |
      | y    | years        | 1          |
      | mon  | months       | 1          |
      | wk   | days         | 7          |
      | d    | days         | 1          |
      | h    | hours        | 1          |
      | min  | minutes      | 1          |
      | s    | seconds      | 1          |
      | ms   | milliseconds | 1          |

  Scenario: Do not create a sidebar for an unrelated project
    Given a temporal layer with unit "d" and step 1
    And the plugin is disabled for this project
    When the time series plugin starts
    Then the time series sidebar is unavailable
    And plugin loading has finished

  Scenario: Do not create a sidebar without temporal layers
    Given the project layers are
      """
      [{"id": "plain"}]
      """
    When the time series plugin starts
    Then the time series sidebar is unavailable

  Scenario: Wait for the host interface before creating the sidebar
    Given a temporal layer with unit "d" and step 1
    And the host interface is not ready
    When the time series plugin starts
    Then the time series sidebar is unavailable
    When the host interface becomes ready
    Then the time series sidebar is available

  Scenario: Open and close the time series panel
    Given a temporal layer with unit "d" and step 1
    When the time series plugin starts
    And I open the time series sidebar
    Then the map time window is "2024-01-01T00:00:00.000Z/2024-01-01T23:59:59.999Z"
    When I close the time series panel
    Then the sidebar is closed and the map time filter is removed

  Scenario: Move forward and backward through time
    Given a temporal layer with unit "d" and step 2
    When the time series plugin starts
    And I open the time series sidebar
    And I move one step forward
    Then the map time window is "2024-01-03T00:00:00.000Z/2024-01-04T23:59:59.999Z"
    When I move one step backward
    Then the map time window is "2024-01-01T00:00:00.000Z/2024-01-02T23:59:59.999Z"
    And the map time information is "2024-01-01 00:00:00 ≤ t < 2024-01-03 00:00:00"

  Scenario: Step one uses intervals and excludes the end date
    Given a temporal layer with unit "d" and step 1
    When the time series plugin starts
    And I open the time series sidebar
    Then the time slider has value 0 and maximum 9
    And the displayed step unit is "Days"
    When I move the time slider to 9
    Then the map time window is "2024-01-10T00:00:00.000Z/2024-01-10T23:59:59.999Z"
    And the map time information is "2024-01-10 00:00:00 ≤ t < 2024-01-11 00:00:00"
    When I move one step backward
    Then the map time window is "2024-01-09T00:00:00.000Z/2024-01-09T23:59:59.999Z"

  Scenario: Step one includes the partial final interval
    Given the project layers are
      """
      [{"id":"rain","qtimeseries":{"units":"h","step":1,"start_date":"2026-12-22T04:00:00Z","end_date":"2026-12-23T09:33:04.302000Z"}}]
      """
    When the time series plugin starts
    And I open the time series sidebar
    And I move the time slider to 29
    Then the map time window is "2026-12-23T09:00:00.000Z/2026-12-23T09:33:04.301Z"

  Scenario: Clip the time window at the end of the layer range
    Given a temporal layer with unit "d" and step 3
    When the time series plugin starts
    And I open the time series sidebar
    And I move the time slider to 3
    Then the map time window is "2024-01-10T00:00:00.000Z/2024-01-10T23:59:59.999Z"

  Scenario: Changing the step resets the timeline and bounds
    Given a temporal layer with unit "d" and step 1
    When the time series plugin starts
    And I open the time series sidebar
    And I move the time slider to 5
    And I set the time step to 2
    Then the time slider has value 0 and maximum 4
    And the map time window is "2024-01-01T00:00:00.000Z/2024-01-02T23:59:59.999Z"
    When I move the time slider to 4
    Then the map time window is "2024-01-09T00:00:00.000Z/2024-01-10T23:59:59.999Z"

  Scenario: A weekly step uses seven days for each interval
    Given a temporal layer with unit "wk" and step 1
    When the time series plugin starts
    And I open the time series sidebar
    And I move one step forward
    Then the map time window is "2024-01-08T00:00:00.000Z/2024-01-10T23:59:59.999Z"

  Scenario: Changing the end date resets the timeline and map
    Given a temporal layer with unit "d" and step 2
    When the time series plugin starts
    And I open the time series sidebar
    And I move the time slider to 2
    Then the map time window is "2024-01-05T00:00:00.000Z/2024-01-06T23:59:59.999Z"
    When I set the end date to "2024-01-07 00:00:00"
    Then the time slider has value 0 and maximum 2
    And the map time window is "2024-01-01T00:00:00.000Z/2024-01-02T23:59:59.999Z"
    When I move the time slider to 2
    Then the map time window is "2024-01-05T00:00:00.000Z/2024-01-06T23:59:59.999Z"

  Scenario: Multi-day windows preserve wall time across daylight saving
    Given the project layers are
      """
      [{"id":"rain","qtimeseries":{"units":"d","step":2,"start_date":"2024-03-08T00:00:00Z","end_date":"2024-03-12T00:00:00Z"}}]
      """
    When the time series plugin starts
    And I open the time series sidebar
    And I move the time slider to 1
    Then the map time window is "2024-03-10T00:00:00.000Z/2024-03-11T23:59:59.999Z"
    And the map time information is "2024-03-10 00:00:00 ≤ t < 2024-03-12 00:00:00"

  Scenario: Switching from weekly to daily steps resets the unit multiplier
    Given a temporal layer with unit "wk" and step 1
    When the time series plugin starts
    And I open the time series sidebar
    And I change the time unit to "days"
    And I move one step forward
    Then the map time window is "2024-01-02T00:00:00.000Z/2024-01-02T23:59:59.999Z"
    When I close the time series panel
    And I open the time series sidebar
    And I move one step forward
    Then the map time window is "2024-01-02T00:00:00.000Z/2024-01-02T23:59:59.999Z"

  Scenario: Play and pause time series animation
    Given a temporal layer with unit "d" and step 1
    When the time series plugin starts
    And I open the time series sidebar
    And I play the animation for one second
    Then the map time window is "2024-01-02T00:00:00.000Z/2024-01-02T23:59:59.999Z"
    When I pause the animation
    Then the time window stays unchanged for two seconds

  Scenario: Keep mutually-exclusive time layers exclusive
    Given the project layers are
      """
      [
        {"id": "rain", "qtimeseries": {
          "start_date": "2024-01-01T00:00:00", "end_date": "2024-01-11T00:00:00"
        }},
        {"id": "snow", "qtimeseries": {
          "start_date": "2024-01-01T00:00:00", "end_date": "2024-01-11T00:00:00"
        }}
      ]
      """
    And "rain" and "snow" belong to a mutually-exclusive group
    And only "rain" is checked on the TOC
    When the time series plugin starts
    And I open the time series sidebar
    Then only time layer "rain" is selected and checked
    When I select time layer "snow"
    Then only time layer "snow" is selected and checked

  Scenario: Start with no selected time layers when none are checked
    Given a temporal layer with unit "d" and step 1
    And no layers are checked on the TOC
    When the time series plugin starts
    And I open the time series sidebar
    Then no time layer is selected
    When I select time layer "rain"
    Then only time layer "rain" is selected and checked
    And the time controls are available
    And the map time window is "2024-01-01T00:00:00.000Z/2024-01-01T23:59:59.999Z"

  Scenario: Remove the last selected time layer
    Given a temporal layer with unit "d" and step 1
    When the time series plugin starts
    And I open the time series sidebar
    When I remove all selected time layers
    Then no time layer is selected and unchecked on the TOC

  Scenario: Start with checked and visible time layers only
    Given the project layers are
      """
      [
        {"id": "hidden", "qtimeseries": {
          "start_date": "2024-01-01T00:00:00", "end_date": "2024-01-11T00:00:00"
        }},
        {"id": "visible", "qtimeseries": {
          "start_date": "2024-01-01T00:00:00", "end_date": "2024-01-11T00:00:00"
        }}
      ]
      """
    And both "hidden" and "visible" are checked on the TOC
    And only "visible" is visible on the TOC
    When the time series plugin starts
    And I open the time series sidebar
    Then only time layer "visible" is selected
