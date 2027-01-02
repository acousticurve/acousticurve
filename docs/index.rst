AcoustiCurve
============

AcoustiCurve finds the fan speeds that make your PC hum, and measures how loud each fan is at every speed. It can then
measure how much each fan cools, and create quieter fan curves for
`FanControl <https://github.com/Rem0o/FanControl.Releases>`_ from both results. It is a free Windows app, and it listens
with a microphone you already have, such as a webcam or a headset.

.. image:: pictures/results-page-light.webp
   :alt: The Results page. The title says "1 of your 4 fans hums, and 1 pulses". Each fan has a bar chart of its loudness
         from 20 to 100%, and the bars at which the rear exhaust fan hums are striped.

This is an early version, tested with simulated PCs and on one real one. Stay at your PC during a test.

What do you want to do?
-----------------------

.. grid:: 1 2 3 3
   :gutter: 3

   .. grid-item-card:: :octicon:`rocket;1.1em` Get started
      :link: getting-started
      :link-type: doc

      From the download to your first result.

   .. grid-item-card:: :octicon:`unmute;1.1em` Set up the microphone
      :link: microphone
      :link-type: doc

      Which one to use, and where to put it.

   .. grid-item-card:: :octicon:`pulse;1.1em` Run the sound test
      :link: sound-test
      :link-type: doc

      What your fans do, and how long it takes.

   .. grid-item-card:: :octicon:`graph;1.1em` Understand the results
      :link: results
      :link-type: doc

      Hums, pulsing and loudness, and what to do about them.

   .. grid-item-card:: :octicon:`flame;1.1em` Get quieter fan curves
      :link: cooling-and-curves
      :link-type: doc

      Measure what each fan cools, then use the new curves.

   .. grid-item-card:: :octicon:`sliders;1.1em` Check FanControl
      :link: fancontrol-settings
      :link-type: doc

      Missing fans and temperatures, GPUs and RPM.

   .. grid-item-card:: :octicon:`shield-check;1.1em` Know what protects your PC
      :link: safety
      :link-type: doc

      Heat, crashes, power cuts and water cooling.

   .. grid-item-card:: :octicon:`tools;1.1em` Solve a problem
      :link: problems
      :link-type: doc

      Messages in the app, and how to fix what they say.

   .. grid-item-card:: :octicon:`dependabot;1.1em` Use an AI assistant
      :link: mcp
      :link-type: doc

      It explains results and guides you. You stay in control.

**Are your fans too slow right now?** Open FanControl and load your own config. That restores your settings.

You can download AcoustiCurve from `GitHub <https://github.com/acousticurve/acousticurve/releases>`_. Its code is there
too, under the GNU GPL, version 3 or later. AcoustiCurve is an independent project and is not affiliated with FanControl
or its author.

.. toctree::
   :hidden:
   :caption: Start here

   getting-started
   microphone
   sound-test
   results

.. toctree::
   :hidden:
   :caption: Quieter fans

   cooling-and-curves
   fancontrol-settings

.. toctree::
   :hidden:
   :caption: Safety and help

   safety
   problems
   testing-0.0.1

.. toctree::
   :hidden:
   :caption: More to do

   sensor-recording
   mcp

.. toctree::
   :hidden:
   :caption: Background

   how-it-works
   recordings
   developing
   release-notes/index
