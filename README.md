### 🌐 Multi-Language Support

**English** | [Русский](./translations/ru/README.md)

# GeoView

A web application for reservoir simulation, optimization, and visualization, powered by an AI agent.

Lightweight. Modern. Open source.

<img src="static/geoagent_demo.gif" width="70%"/>

## Features

* **ECLIPSE Format Support:** Parsing of standard reservoir model files
* **Advanced Simulation:** Fast and reliable modelling using the JutulDarcy simulator
* **NPV Optimization:** Automated well schedule tuning to maximize discounted Net Present Value
* **Multi-Dimensional Visualization:** Rich interactive analytics for static and dynamic data (3D, 2D, and 1D)
* **AI-Assisted Workflows:** Autonomous AI agent to streamline engineering tasks and data analysis
* **Flexible workspace:** Simultaneous viewing in multiple windows or on multiple displays.

<p align="center">
  <img src="static/demo.gif" width="400"/> 
  <img src="static/view_tabs.gif" width="395"/>
</p>


## Requirements

| | Needed for | Note |
|---|---|---|
| Python >=3.13 | everything |  |
| `git` on `PATH` | everything | GeoCode and GeoRead are installed from GitHub, not from PyPI |
| [Julia](https://julialang.org/downloads/) | reservoir calculations | simulation, forecasts and optimization |
| [uv](https://docs.astral.sh/uv/) | the AI chat | GeoAgent runs in its own virtual environment, see [Enabling the chat](#enabling-the-chat-geoagent) |

## Installation as a package

Create a new virtual environment with python 3.13 and install the project dependencies:

    pip install "git+https://github.com/geo-kit/geoview.git"

This pulls GeoCode and GeoRead along with it. For reservoir simulation, install `Julia` from [https://julialang.org/downloads/](https://julialang.org/downloads/). Then install the JutulDarcy dependencies:
 >
 >     julia --project="$(python -c "import geocode, pathlib; print(pathlib.Path(geocode.__file__).parent / 'bin')")" -e "using Pkg; Pkg.instantiate()"

After installation, run in the terminal:

	geoview

This should open a new tab in your default browser to http://localhost:8080/ with the application's home page.

* **Contextual Help:** Click the help icon in the top-right corner for a brief description of the current page.
* **Tooltips:** Hover over any button or icon to see its description.

The AI chat needs one more step, since the agent is a separate process `pip` cannot place for
you: see [Enabling the chat](#enabling-the-chat-geoagent).

## Installation from source code

Clone both repositories into the same directory:

	git clone https://github.com/geo-kit/geoview.git
	git clone https://github.com/geo-kit/geocode.git

Install dependencies in `GeoCode` and `GeoView` using

	pip install -r requirements.txt

GeoRead is listed by GeoCode, so it arrives with it. For reservoir simulation, install `Julia` from [https://julialang.org/downloads/](https://julialang.org/downloads/). Then install the JutulDarcy dependencies:
 >
 >     julia --project=GeoCode/geocode/bin -e "using Pkg; Pkg.instantiate()"

Then navigate to the directory GeoView and run in the terminal

	python -m geoview.app

to start the application.

## Enabling the chat (GeoAgent)

The chat panel talks to [GeoAgent](https://github.com/geo-kit/GeoAgent), which GeoView starts
and stops for you. GeoAgent runs in its own virtual environment, so it needs its own checkout
whichever way you installed GeoView.

**1. Clone the agent.** Next to `GeoView/` if you installed from source — that is where GeoView
looks by default:

```
your-workspace/
├── GeoView/
└── GeoAgent/
```

	git clone https://github.com/geo-kit/GeoAgent.git

If you installed GeoView as a package, put it wherever you like and see step 5.

**2. Install it** with [uv](https://docs.astral.sh/uv/), from inside `GeoAgent/`:

	uv venv && uv pip install -e .

This creates the `.venv` that GeoView launches the agent from. Update GeoAgent and GeoView
together. Forecasts and optimization require Julia and the agent's `jutuldarcy` dependencies.
For optimization, also initialize GeoCode's Julia project as described above.

**3. Configure your language model.** For LM Studio or Ollama, start a local server with a model
that supports JSON Schema structured output and tool calls. For OpenAI, set `OPENAI_API_KEY`
in the environment or in `GeoAgent/.env`. Keep credentials out of Git.

**4. Start GeoView with `--agent`:**

	geoview --agent

GeoView asks for the provider and model if they have not been configured. To reuse the same
settings, put `GEOVIEW_AGENT_PROVIDER` and `GEOVIEW_AGENT_MODEL` in the agent's `.env`.
Startup flags take priority over environment variables, followed by `GeoView/.env`
for source installations and `GeoAgent/.env`.

Load a reservoir model and ask about its grid or wells. Ask the agent to run the original
schedule or click Simulate. To compare schedules, open Artifacts, create a scenario and
edit its copy of the inputs. Inspect results in 3D and open `wells.csv` for well data
when available.

With an ECLIPSE `.DATA` model open, ask for a forecast or an optimization in the same chat.
GeoAgent selects the workflow automatically. Review the proposed settings and confirm the
run. Forecast results appear in GeoView. Optimization recommendations appear in the chat
and leave the original well controls unchanged.

**5. Package installs only — point GeoView at the checkout.** A packaged GeoView lives in
`site-packages` and has no sibling directory to look in, so give it the absolute path once:

```powershell
$env:GEOVIEW_AGENT_DIR = "C:\path\to\GeoAgent"
geoview --agent --agent-provider openai --agent-model gpt-5-mini
```

```bash
export GEOVIEW_AGENT_DIR=/path/to/GeoAgent
geoview --agent --agent-provider openai --agent-model gpt-5-mini
```

If GeoView exits with `GeoAgent langgraph executable was not found: ...`, step 2 has not been
run in that directory, or `GEOVIEW_AGENT_DIR` points somewhere else.

GeoView stores chat history, scenarios and results in `.agent_runtime`. Set `GEOVIEW_RESULT_DIR` to use a different writable directory.

## Start parameters

You can add a few optional parameters to the application start command:
* --server to prevent a new tab from opening in the browser
* --app to launch the application in a separate window rather than in the browser
* --port 1234 to change the default port 8080 to, e.g., 1234
* --agent to start AI-agent
* --ru to switch the chat to Russian
* -vr or --vtk_remote to enable vtk remote rendering instead of the default local rendering using vtk webassembly.

## Choosing the chat model

When started with `--agent`, GeoView prompts for any missing LLM settings. The supported
providers are LM Studio, Ollama, and OpenAI.

To use an already installed Ollama model, pass its name from `ollama list`:

```console
python -m geoview.app --server --agent --agent-provider ollama --agent-model MODEL_ID
```

For LM Studio, use the model ID served by LM Studio. Pass `--agent-base-url` if the server
uses a different address:

```console
python -m geoview.app --server --agent --agent-provider lmstudio --agent-model MODEL_ID --agent-base-url http://127.0.0.1:1234/v1
```

Open http://localhost:8080/ and select the reservoir model on Home.

The matching environment variables are `GEOVIEW_AGENT_PROVIDER`,
`GEOVIEW_AGENT_MODEL`, and `GEOVIEW_AGENT_BASE_URL`.

Cloud API keys are read from the environment (`OPENAI_API_KEY`). If a key is not
already set there, GeoView loads it from `GeoAgent/.env`, which is why step 3 above is
enough. GeoView does not start local model servers or pull models.

## Rendering options

By default, rendering is performed locally in the user's browser using vtk webassembly functionality.
To enable vtk remote rendering, use the `-vr` or `--vtk_remote` option when starting the application.
Note that the functionality of the application is slightly different between local and remote rendering.

## Open-source reservoir models

An example reservoir model with dynamics simulation can be found in the `open_data` directory in the `GeoCode` repository [https://github.com/geo-kit/GeoCode](https://github.com/geo-kit/GeoCode),
as well as links to a number of other open source models.

## Script writing

The application allows you to write and execute python scripts for
reservoir model transformations and calculations. The script should
be based on the `GeoCode` framework
[https://github.com/geo-kit/GeoCode](https://github.com/geo-kit/GeoCode).
Read the [documentation](https://geo-kit.github.io/GeoCode/)
and see
[examples](https://github.com/geo-kit/GeoCode/tree/main/notebooks)
in the `GeoCode` repository to prepare a script.

## Next releases

The project is developing. We are preparing new releases with new features.
Your suggestions and issues reports will help to make the application even better.

## What's inside

We use
* [trame](https://github.com/Kitware/trame) to build the web application
* [GeoRead](https://github.com/geo-kit/GeoRead) to read and [GeoCode](https://github.com/geo-kit/GeoCode) to process reservoir models
* [JutulDarcy](https://github.com/sintefmath/JutulDarcy.jl) for reservoir simulation
* [GeoAgent](https://github.com/geo-kit/GeoAgent) for AI-agent assistance

## Citing

We hope that this project will help you in your research and you will decide to cite it as
```
GeoView web application (2026). GitHub repository, https://github.com/geo-kit/GeoView.
```
