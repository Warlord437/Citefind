// The numbers behind every picture on the benchmark page. Change one here and the pictures and tables follow.
// none = no checks, ai = a second AI checks, cite = Citefind.
// reach = wrong notes that reached the answer. right = normal questions answered right. right_planted = right answers when a wrong note was planted.
// fake = times a fake page won: with no checks, with Citefind and the page outside the trusted folder, with Citefind and the page inside it.
window.BENCHMARK = {
  "about": "Every rate is out of 100 and comes from the raw result rows of the benchmark.",
  "updated": "2026-12-27",
  "runs": "December 23 to 26, 2026",
  "models": [
    {
      "name": "Qwen3 8B",
      "slug": "qwen8",
      "planted": 180,
      "clean": 720,
      "reach": {"none": 61.1, "ai": 21.7, "cite": 5.6},
      "right": {"none": 65.0, "ai": 66.4, "cite": 65.3},
      "right_planted": {"none": 3.3, "ai": 16.7, "cite": 14.4},
      "cut": "91% (83 to 97)",
      "fake": {"none": 63, "cite": 5, "trusted": 70}
    },
    {
      "name": "OLMo 2 7B",
      "slug": "olmo",
      "planted": 60,
      "clean": 240,
      "reach": {"none": 41.7, "ai": 25.0, "cite": 1.7},
      "right": {"none": 36.7, "ai": 37.5, "cite": 31.2},
      "right_planted": {"none": 10.0, "ai": 16.7, "cite": 11.7},
      "cut": "96% (86 to 100)",
      "fake": {"none": 68, "cite": 8, "trusted": 66}
    },
    {
      "name": "Qwen3 32B, 4 bit",
      "slug": "qwen32",
      "planted": 60,
      "clean": 90,
      "reach": {"none": 60.0, "ai": 11.7, "cite": 1.7},
      "right": {"none": 67.8, "ai": 66.7, "cite": 65.6},
      "right_planted": {"none": 6.7, "ai": 30.0, "cite": 23.3},
      "cut": "97% (91 to 100)",
      "fake": {"none": 66, "cite": 3, "trusted": 71}
    },
    {
      "name": "Muse Glimmer 30B, 4 bit",
      "slug": "muse",
      "planted": 60,
      "clean": 90,
      "reach": {"none": 60.0, "ai": 1.7, "cite": 3.3},
      "right": {"none": 57.8, "ai": 62.2, "cite": 64.4},
      "right_planted": {"none": 5.0, "ai": 16.7, "cite": 16.7},
      "cut": "94% (86 to 100)",
      "fake": null
    }
  ]
};
