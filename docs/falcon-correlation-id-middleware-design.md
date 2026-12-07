# Design and implementation of a correlation ID middleware for the Falcon web framework

## 1. Introduction

### 1.1. Purpose and scope of the report

This report provides an expert-level design for a correlation ID middleware
specifically tailored for the Falcon web framework. The primary objective is to
establish a robust mechanism for generating, managing, and propagating
correlation IDs throughout the request lifecycle within a Falcon application
and across distributed services. The scope of this report encompasses:

- The retrieval of correlation IDs from incoming request headers or the
  generation of new identifiers if not present or if the source is untrusted.
- The integration of these correlation IDs into the application's logging
  infrastructure, alongside contextual information such as the currently
  authenticated user.
- Strategies for propagating the correlation ID to downstream HTTP services,
  with a focus on the `httpx` library, and to asynchronous task queues managed
  by Celery.
- A survey of existing literature and common practices in correlation ID
  management to inform the proposed design.

The design aims to be comprehensive, offering guidance on architecture,
implementation details, and operational considerations.

### 1.2. The imperative of correlation IDs in modern architectures

In contemporary software development, particularly with the prevalence of
microservice architectures and distributed systems, the complexity of tracing
individual requests or transactions has significantly increased. A single user
interaction may trigger a cascade of calls across numerous independent
services, each potentially generating its own logs and telemetry data. Without
a common identifier, diagnosing issues, understanding system behaviour, or
performing end-to-end tracing becomes a formidable challenge.

Correlation IDs address this challenge by providing a unique identifier that is
attached to an initial request and then propagated consistently across all
services and components involved in processing that request. This "request
passport" creates a traceable thread through the distributed landscape. The
benefits are manifold:

- **Enhanced traceability:** Simplifies the tracking of a request's journey
  through multiple services.
- **Simplified debugging:** Allows developers and operators to quickly
  aggregate and filter logs from various sources pertinent to a specific
  transaction, dramatically reducing the mean time to resolution (MTTR) for
  issues.
- **Improved log analysis:** Facilitates more effective operational monitoring
  and analysis of request flows, performance bottlenecks, and error patterns.
- **Coherent operational view:** Provides a unified view of how different parts
  of a system interact to fulfil a request.

The transition from monolithic applications, where debugging paths were often
contained within a single codebase, to distributed systems has made correlation
IDs not merely a convenience but a foundational element for maintaining
observability and operational control.

### 1.3. Report structure overview

This report is structured to guide the reader from foundational concepts to a
detailed design and implementation strategy. Section 2 presents a literature
survey, examining the principles of correlation ID management and existing
solutions. Section 3 delves into the core design of the Falcon correlation ID
middleware, covering its architecture, ID lifecycle, contextual storage,
logging integration, and downstream propagation techniques. Section 4 provides
concrete implementation guidance and code examples for key components. Finally,
Section 5 offers a conclusion and recommendations for deployment and potential
future enhancements.

## 2. Literature survey: foundations of correlation ID management

A thorough understanding of existing practices and principles is essential
before designing a new correlation ID solution. This section surveys the
relevant literature and common approaches.

### 2.1. Core principles and benefits

A correlation ID is a unique identifier assigned to a request or a series of
related operations, allowing for the tracking and linking of activities across
different components or services in a distributed system. The fundamental
benefit is the ability to create a coherent narrative for a transaction as it
traverses various parts of an application. This is particularly crucial for log
correlation, which allows navigation to all logs belonging to a particular
trace, or vice-versa.[^1] By including the correlation ID in logs, it becomes
simple to retrieve all log entries generated from a single HTTP request or a
distributed transaction.[^2] This significantly aids in debugging, monitoring,
and understanding the flow of operations within complex systems.

### 2.2. Common header conventions for correlation IDs

For HTTP-based services, correlation IDs are typically transmitted via request
headers. While no single standard is universally mandated, several conventions
have emerged. The user query specifies `X-Correlation-ID`, which is a common
choice. Another widely used header is `X-Request-ID`.[^2] Organizations may
also define their own specific headers, such as `concur-correlationid` used by
SAP Concur[^4] or the `Kong-Request-ID` header added by the Kong API gateway.[
^5]

The existence of multiple common header names (e.g., `X-Correlation-ID`,
`X-Request-ID`) and organization-specific headers suggests that while a de
facto standard around "X-Something-ID" has formed, the precise name can vary.
This implies that a robust middleware solution should ideally allow
configuration of the header name it inspects and propagates, even if it
defaults to a specific one like `X-Correlation-ID`. Consistency within a given
ecosystem of services is paramount for the effectiveness of correlation IDs.

### 2.3. UUIDv7 as a modern choice for identifiers

The choice of identifier format is crucial. Universally Unique Identifiers
(UUIDs) are commonly used. The user query specifies UUIDv7, a newer version of
the UUID standard. UUIDv7 is designed to be time-sortable, which is a
significant advantage.[^6] Its structure typically combines a Unix timestamp
(milliseconds since epoch) with random bits, ensuring both uniqueness and
chronological ordering when sorted lexicographically.[^6] This time-sortable
property is particularly beneficial for database indexing and querying logs
based on time ranges, potentially improving performance for such operations.[^6]

UUIDv7 offers precise timestamping, with RFC 9562 specifying millisecond
precision by default.[^6] This contrasts with UUIDv4, which is entirely random
and thus offers no inherent time ordering. UUIDv1 is time-based but has been
criticized for potential privacy concerns due to the inclusion of the MAC
address of the generating machine[^6], and UUIDv7 aims to provide better
entropy characteristics than UUIDv1.[^7] The time-ordered nature of UUIDv7,
combined with its uniqueness properties, makes it an excellent candidate for
correlation IDs, especially in systems where IDs might be used as database
primary keys or frequently queried in a time-sensitive manner.

### 2.4. Survey of existing middleware and approaches in the Python ecosystem

Several libraries and patterns exist within the Python ecosystem for handling
correlation IDs. A notable example is `asgi-correlation-id`, a middleware
designed for ASGI frameworks like FastAPI and Starlette.[^2] Although Falcon
can operate in both WSGI and ASGI modes, the feature set of
`asgi-correlation-id` provides a valuable reference. Its capabilities include
reading correlation IDs from headers (configurable, defaulting to
`X-Request-ID`), generating new UUIDs if no ID is found, providing a logging
filter to inject the ID into log records, and offering support for propagating
IDs to Celery tasks.[^2]

Application Performance Monitoring (APM) tools, such as Elastic APM, also
employ similar concepts by injecting trace and transaction IDs into logs to
enable correlation between application logs and performance traces.[^1] These
IDs serve a purpose analogous to correlation IDs for observability.

The `asgi-correlation-id` library, despite its ASGI focus, serves as a strong
conceptual blueprint for the Falcon middleware. Its comprehensive feature
set—configurable header names, customizable ID generators and validators,
logging integration, and Celery support—aligns closely with the requirements
outlined in the user query. Therefore, its design patterns and capabilities can
inform the development of a similar middleware for Falcon, adapted to Falcon's
specific middleware API and operational modes.

### 2.5. Disambiguation: Falcon web framework vs. other "Falcon" tools

It is important to clarify that this report pertains exclusively to the Falcon
*web framework* (available at `falconframework.org`), a minimalist Python
framework for building web APIs. Searches for "Falcon correlation ID" may also
surface information related to other products or tools that share the "Falcon"
name, such as CrowdStrike Falcon, a cybersecurity platform. For instance,
`falconpy` is a Python SDK for interacting with the CrowdStrike Falcon API and
includes functionalities related to "correlation rules" within that security
context.[^9] Similarly, discussions around CrowdStrike's NG-SIEM might refer to
correlation of security events.[^10] These are distinct from the web framework
context of this report and are not directly relevant to the design of the
proposed middleware.

## 3. Design: Falcon correlation ID middleware

This section details the design of the correlation ID middleware for the Falcon
web framework, addressing its architecture, ID lifecycle management, contextual
data storage, logging integration, and downstream propagation strategies.

### 3.1. Middleware component architecture

#### 3.1.1. Falcon middleware class structure

Falcon middleware components are classes that implement specific methods to
hook into the request/response processing lifecycle.[^11] For a WSGI
application, these methods typically include:

- `process_request(self, req, resp)`: Processes the request before it is routed
  to a resource. This is the primary method for retrieving or generating the
  correlation ID.
- `process_resource(self, req, resp, resource, params)`: Processes the request
  after routing but before the resource's responder method is called. While
  optional for this specific use case, it's part of the Falcon middleware
  interface.
- `process_response(self, req, resp, resource, req_succeeded)`: Post-processes
  the response before it is sent back to the client. This can be used to add
  the correlation ID to response headers and for cleanup tasks.

If the Falcon application is running in ASGI mode, these methods will be
`async`.[^11] ASGI middleware can also include
`process_startup(self, scope, event)` and
`process_shutdown(self, scope, event)` to handle ASGI lifespan events, though
these are not directly involved in per-request correlation ID handling.[^11]

The implementation exposes WSGI and ASGI as separate public classes:
`CorrelationIDMiddleware` for `falcon.App` and `CorrelationIDMiddlewareASGI` for
`falcon.asgi.App`. Both classes delegate to the private
`_CorrelationIDMiddlewareBase` in `falcon_correlate.middleware_base`, where
incoming ID selection, response-header echoing, and `ContextVar` cleanup are
shared. Public middleware keyword calls remain available: the base checks for a
conflict between `config` and individual options, then delegates those options
to `CorrelationIDConfig.from_kwargs` for validation and configuration
resolution. The ASGI class adapts Falcon's hook shape with
`async process_request(self, req, resp)` and
`async process_response(self, req, resp, resource, req_succeeded)` methods.

The ASGI variant relies on the same module-level `correlation_id_var` as the
WSGI variant. Each request stores the `contextvars.Token` returned by
`correlation_id_var.set()` on `req.context._correlation_id_reset_token`.
Response processing resets the variable with that token and clears the stored
token. Unit property tests, Falcon ASGI integration tests, and BDD scenarios
verify that concurrent async request tasks observe only their own correlation
ID while running and that ambient context is clear after request completion.

**Figure 2 screen reader caption:** Sequence diagram showing the ASGI
concurrency test driver launching overlapping requests through an async
conductor, `CorrelationIDMiddlewareASGI` setting a distinct
`correlation_id_var` value per task, `ASGIInterleavedCorrelationResource`
waiting at a shared barrier before reading each task's value again, and
response processing resetting each stored token before the test driver verifies
isolation and post-completion cleanup.

```mermaid
sequenceDiagram
    participant TestDriver
    participant AsyncConductor
    participant CorrelationIDMiddlewareASGI
    participant correlation_id_var
    participant ASGIInterleavedCorrelationResource

    rect rgba(70, 130, 180, 0.5)
        TestDriver->>AsyncConductor: launch concurrent simulate_get(id1, id2, ...)
    end

    par Task 1
        AsyncConductor->>CorrelationIDMiddlewareASGI: process_request(req, id1)
        CorrelationIDMiddlewareASGI->>correlation_id_var: set(id1)
        AsyncConductor->>ASGIInterleavedCorrelationResource: on_get - snapshot pre-barrier id1
    and Task 2
        AsyncConductor->>CorrelationIDMiddlewareASGI: process_request(req, id2)
        CorrelationIDMiddlewareASGI->>correlation_id_var: set(id2)
        AsyncConductor->>ASGIInterleavedCorrelationResource: on_get - snapshot pre-barrier id2
    end

    rect rgba(60, 179, 113, 0.5)
        ASGIInterleavedCorrelationResource->>ASGIInterleavedCorrelationResource: await asyncio.Event
        ASGIInterleavedCorrelationResource->>correlation_id_var: read post-barrier per task
    end

    par Task 1 Reset
        AsyncConductor->>CorrelationIDMiddlewareASGI: process_response
        CorrelationIDMiddlewareASGI->>correlation_id_var: reset(token1)
    and Task 2 Reset
        AsyncConductor->>CorrelationIDMiddlewareASGI: process_response
        CorrelationIDMiddlewareASGI->>correlation_id_var: reset(token2)
    end

    rect rgba(178, 34, 34, 0.5)
        TestDriver->>correlation_id_var: assert all isolation invariants
        TestDriver->>correlation_id_var: assert ambient is None post-completion
    end
```

Response processing writes the configured correlation header before cleanup when
`echo_header_in_response` is enabled and a request ID is present. Cleanup then
clears the stored reset token and resets `correlation_id_var` in a `finally`
path, so request-local state is cleared even if response header mutation raises
an exception.

#### 3.1.2. Integrating with Falcon's request/response cycle

The correlation ID logic will primarily reside in the process_request and
process_response methods.

In process_request:

1. `_resolve_correlation_id` reads the incoming header and selects it only
   when the source is trusted and validation succeeds; otherwise, it generates
   a new ID. `_can_accept_incoming_id` checks trust before validation and logs
   a DEBUG rejection for an invalid ID from a trusted source. This query does
   not write request or `ContextVar` state.
2. `_store_request_correlation_id` stores the selected ID on
   `req.context.correlation_id`, sets the configured `ContextVar`, and stores
   the returned reset token on the request context.

These helpers are private shared-base implementation details and do not add to
the package's public exports.

Falcon middleware components are executed hierarchically. If multiple
middleware components are registered, their `process_request` methods are
called in order, followed by `process_resource` methods in the same order, then
the resource responder, and finally `process_response` methods in reverse
order.[^11] This execution model ensures that once the correlation ID
middleware sets the ID in `process_request`, it becomes available to subsequent
middleware layers and the target resource handler.

Falcon provides `req.context` and `resp.context` objects for passing
application-specific data through the request lifecycle.[^11] The correlation
ID can be stored in `req.context` to make it easily accessible within
Falcon-specific code.

In `process_response`:

1. The middleware can retrieve the correlation ID (e.g., from `req.context` or
   a more global context storage).
2. Optionally, it can add this ID to the outgoing response headers (e.g.,
   `X-Correlation-ID`), a feature seen in libraries like
   `asgi-correlation-id`.[^2]
3. Perform any necessary cleanup, such as resetting context-local variables.

**Figure 1 screen reader caption:** Sequence diagram showing a client request
entering a Falcon application, the correlation middleware resolving the ID
before storing it in request context and the `ContextVar`, the resource
handling the request, and `process_response` optionally echoing the correlation
ID header before resetting the stored context variable token.

```mermaid
sequenceDiagram
    actor Client
    participant FalconApp
    participant CorrelationIDMiddleware
    participant Resource
    participant Request
    participant ContextVar
    participant Response

    Client->>FalconApp: HTTP request
    FalconApp->>CorrelationIDMiddleware: process_request(req, resp)
    CorrelationIDMiddleware->>CorrelationIDMiddleware: resolve correlation ID
    CorrelationIDMiddleware->>Request: store context.correlation_id
    CorrelationIDMiddleware->>ContextVar: set correlation ID
    CorrelationIDMiddleware->>Request: store ContextVar reset token
    CorrelationIDMiddleware-->>FalconApp: return

    FalconApp->>Resource: on_request(req, resp)
    Resource-->>FalconApp: return

    FalconApp->>CorrelationIDMiddleware: process_response(req, resp, resource, req_succeeded)
    CorrelationIDMiddleware->>Request: read context.correlation_id
    alt echo_header_in_response enabled and correlation_id present
        CorrelationIDMiddleware->>Response: set_header(header_name, correlation_id)
    end
    CorrelationIDMiddleware->>CorrelationIDMiddleware: reset correlation_id_var with stored token
    CorrelationIDMiddleware-->>FalconApp: return

    FalconApp-->>Client: HTTP response with optional correlation-id header
```

A middleware method can short-circuit request processing by setting
`resp.complete = True`, causing Falcon to skip subsequent `process_request`,
`process_resource`, and responder methods, but still execute `process_response`
methods.[^11] This is generally not needed for correlation ID handling but is a
feature of Falcon's middleware system.

### 3.2. Correlation ID lifecycle management

#### 3.2.1. Retrieval from `X-Correlation-ID` header

Within the `process_request` method, the middleware will access `req.headers` (a
`dict`-like object) to look for the configured correlation ID header,
defaulting to `X-Correlation-ID`. If the header is present and non-empty, its
value will be considered as a candidate correlation ID.

#### 3.2.2. Defining and identifying "trusted sources"

A critical aspect is determining whether to trust an incoming correlation ID.
This trust should be granted only if the request originates from a known,
controlled upstream source, such as an API gateway, a load balancer, or another
internal service that is already part of the trusted correlation ID ecosystem.

The identification of trusted sources will typically be based on the IP address
of the direct peer connection, available via `req.remote_addr`. The middleware
will be configurable with a list of trusted IP addresses or subnets. If
`req.remote_addr` matches an entry in this list, an incoming `X-Correlation-ID`
header value can be accepted. Otherwise, or if the header is missing, a new ID
must be generated.

It is important to understand the implications of IP address headers when
services are behind proxies. `req.remote_addr` will provide the IP of the
immediate upstream client (e.g., the proxy itself). Headers like
`X-Forwarded-For` (XFF) may contain the original client's IP address.[^13]
However, XFF headers can be spoofed by a malicious client if the edge proxy or
load balancer does not properly sanitize or overwrite them.[^14] Therefore, for
the purpose of trusting an *incoming correlation ID*, the most secure approach
is to base the trust decision on `req.remote_addr` being a known, internal,
trusted proxy or load balancer. This component is then responsible for managing
the `X-Correlation-ID` header from external, untrusted clients (e.g., by
stripping it or generating a new one before forwarding the request internally).
The list of trusted IPs for the middleware should thus consist of the IP
addresses of these internal infrastructure components.

If an incoming ID is accepted, it may optionally be validated (see section
3.2.4).

#### 3.2.3. UUIDv7 generation and library choice

If no correlation ID is found in the header, if the source is not trusted, or
if an incoming ID fails validation, the middleware must generate a new UUIDv7.
UUIDv7 is chosen for its time-sortable properties and improved characteristics
over older UUID versions.[^6]

Several Python libraries are available for generating UUIDv7s. The standard
library uuid module includes uuid.uuid7() in Python 3.14 and later.[^15] For
applications using older Python versions, external libraries or backporting the
CPython implementation[^16] are necessary.

It is crucial to select a library that adheres to the latest UUIDv7
specification (RFC 9562, which obsoletes RFC 4122), particularly regarding
millisecond precision for the timestamp component.[^6] Some older libraries or
implementations might use outdated draft specifications with different
precision levels (e.g., nanosecond precision), which could lead to
compatibility issues or unexpected sorting behaviour.[^16]

The following table summarizes some available options for UUIDv7 generation:

| Library Name   | PyPI Link                      | Function for UUIDv7  | Key Features/Standard Compliance                  | Last Updated | Notes                                                                 |
| -------------- | ------------------------------ | -------------------- | ------------------------------------------------- | ------------ | --------------------------------------------------------------------- |
| `uuid6`        | `pypi.org/project/uuid6/`      | `uuid6.uuid7()`      | Implements draft RFC for v6, v7, v8; time-ordered | Mid-2023     | Provides `uuid7()`. Recommended for new systems over v1/v6.           |
| `uuid-v7`      | `pypi.org/project/uuid-v7/`    | `uuid_v7.generate()` | Aims for latest spec, simple API                  | Early 2024   | Appears viable and focused specifically on UUIDv7.                    |
| `uuid-utils`   | `pypi.org/project/uuid-utils/` | `uuid_utils.uuid7()` | General UUID utilities, includes v7 generation    | Recent       | Mentioned as a preferable option in community discussions.            |
| `uuid7` (old)  | `pypi.org/project/uuid7/`      | `uuid7.uuid7()`      | Based on an old draft (nanosecond precision)      | 2021         | **Should be avoided** due to outdated specification adherence.        |
| CPython `uuid` | N/A (Standard Library)         | `uuid.uuid7()`       | Official standard library implementation          | Python 3.14  | For older Python, consider copying source from CPython `Lib/uuid.py`. |

*Table 1: Available options for UUIDv7 generation in Python.*

The choice of library should be guided by its maintenance status, adherence to
the current UUIDv7 specification, and the Python versions targeted by the
application.

#### 3.2.4. Validation of incoming correlation IDs (optional but recommended)

It is advisable to include an optional validation step for correlation IDs
received from upstream services, even if those services are trusted. This
validation can check if the ID conforms to an expected format (e.g., is a valid
UUID string). The `asgi-correlation-id` library, for example, includes a
`validator` parameter for this purpose.[^2] If validation fails, the middleware
should generate a new ID to ensure that malformed or potentially problematic
identifiers do not propagate through the system. This helps maintain the
integrity and consistency of correlation IDs. A simple default validator could
check for standard UUID format (any version), while allowing for more specific
validation if needed.

### 3.3. Contextual storage with `contextvars`

To make the correlation ID (and other request-scoped data like the logged-in
user ID) available throughout the application code during the processing of a
single request, Python's `contextvars` module is the recommended mechanism.[^17]
`contextvars` provide a way to manage context-local state that is correctly
handled across threads and asynchronous tasks, which is essential for web
applications.

#### 3.3.1. Storing correlation ID and user ID

At the module level where the middleware is defined, `ContextVar` instances
will be created for the correlation ID and the user ID:

```python
import contextvars

correlation_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "correlation_id", default=None
)
user_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "user_id", default=None
)
```

In the `process_request` method of the middleware, after the correlation ID has
been retrieved or generated, its value will be set using
`correlation_id_var.set(value)`. The token returned by `set()` should be stored
if manual reset is planned.[^17]

The logged-in user's ID would typically be determined by an authentication
middleware. If the correlation ID middleware runs *after* authentication, it
can potentially access the user information from `req.context` (if the auth
middleware places it there) and set `user_id_var`. If it runs *before*
authentication, the authentication middleware itself should be responsible for
setting `user_id_var` once the user is identified.

#### 3.3.2. Accessing contextual data

Other parts of the application, such as logging filters, downstream service
clients, or business logic modules, can then retrieve these values using
`correlation_id_var.get()` and `user_id_var.get()`.[^17] If a default value was
provided during `ContextVar` creation, `get()` will return that if the variable
hasn't been set in the current context; otherwise, a `LookupError` will be
raised if no default is available and the variable is not set.

#### 3.3.3. Interaction with Falcon's `req.context`

Falcon's `req.context` object is designed for passing application-specific data
within the scope of a single request.[^11] While `contextvars` offer a more
general, library-agnostic solution for context propagation, especially useful
for helper functions or libraries that do not have access to Falcon's `req`
object, it can also be convenient to populate `req.context`.

A balanced approach is to use `contextvars` as the primary and authoritative
store for the correlation ID and user ID. This ensures broad accessibility. As
a convenience, the middleware can copy these values into `req.context` (for
example, `req.context.correlation_id = correlation_id_var.get()`), providing
handlers easy access via `req.context` while retaining broader availability
through `contextvars`.

#### 3.3.4. Clearing context variables

It is crucial to clear or reset context variables at the end of each request.
This prevents data from one request from "leaking" into another, which can
occur in persistent application server environments where threads or workers
might be reused. This cleanup should typically happen in the `process_response`
method of the middleware.

If the `token` from `var.set()` was stored, `var.reset(token)` can be used to
restore the `ContextVar` to its state before `set()` was called in the current
context.[^17] Alternatively, if using libraries like `structlog` that provide
context management utilities, functions like
`structlog.contextvars.clear_contextvars()` might be available to clear all
`structlog`-managed context variables.[^18] For manually managed `ContextVar`s,
explicit `reset` or setting them back to `None` (if a new `set` is done at the
start of each request) is necessary.

### 3.4. Logging integration

A primary use of correlation IDs is to enhance logging. The goal is to include
the correlation ID and the current user's ID in every log message generated
during the processing of a request.

Logging integration has two distinct responsibilities. The filter *enriches*
each record with the contextual values; the formatter *renders* those values
into text. Enrichment must keep the raw value so it can still be propagated to
downstream services. Rendering is the output boundary where untrusted text has
to be made safe, because a plaintext sink turns a stray line break into a
forged log entry (CWE-117).

#### 3.4.1. Injecting correlation ID and user ID via `logging.Filter`

The standard Python `logging` module can be extended using a custom
`logging.Filter`.[^19] This filter will be added to the relevant logger
configurations. Its `filter` method, called for each `LogRecord`, will:

1. Retrieve the correlation ID from `correlation_id_var.get()`.
2. Retrieve the user ID from `user_id_var.get()`.
3. Add these values as new attributes to the `LogRecord` object (e.g.,
   `record.correlation_id = ...`, `record.user_id = ...`). If the values are
   not set in the context, a default placeholder (e.g., `'-'` or `None`) can be
   used. The `asgi-correlation-id` library provides a similar
   `CorrelationIdFilter`.[^2]

Example structure for such a filter:

```python
import logging


class ContextualLogFilter(logging.Filter):
    def filter(self, record):
        record.correlation_id = correlation_id_var.get()
        record.user_id = user_id_var.get()
        # Potentially add other contextual data
        return True
```

This filter should then be added to the appropriate handlers in the logging
configuration. It only enriches records: it neither validates nor escapes the
values, so the rendering step described in §3.4.2 is what keeps plaintext
output safe.

#### 3.4.2. Configuring log formatters

Once the custom filter adds these attributes to `LogRecord` objects, the log
formatters need to include them in the output and make their values safe for
plaintext sinks. A stock `logging.Formatter` interpolates the values verbatim,
so a correlation ID or user ID containing a line break can forge additional log
lines. `ContextualLogFormatter`, defined in `middleware_utils.py`, subclasses
`logging.Formatter` and escapes control characters in `correlation_id` and
`user_id` on a shallow copy of the record before formatting. The original
record, the context variables and every propagation path keep the raw values.
For example:

```python
LOG_FORMAT = (
    "%(asctime)s - [%(levelname)s] - [%(correlation_id)s] - "
    "[%(user_id)s] - %(name)s - %(message)s"
)
formatter = ContextualLogFormatter(LOG_FORMAT)
```

This will ensure that the correlation ID and user ID appear in the formatted
log messages without letting their content break the line structure.[^1] The
escaping rules and rejected alternatives are recorded in §4.6.10. The
constructor accepts the same `fmt`, `datefmt`, `validate` and keyword-only
`defaults` arguments as `logging.Formatter`, and accepts percent or template
style; brace style is rejected at construction. `dictConfig` can therefore
select the class with `"class": "falcon_correlate.ContextualLogFormatter"`.

#### 3.4.3. (Optional) Considerations for `structlog`

If the application uses `structlog` for structured logging, integrating context
variables is often more straightforward.[^18] `structlog` provides processors
like `structlog.contextvars.merge_contextvars()` which can be added to the
processor chain.[^18] This processor only merges values bound via
`structlog.contextvars.bind_contextvars()`. A custom processor or bridging
middleware is still required to expose `correlation_id_var` and `user_id_var` to
`structlog` event dictionaries.

For applications already employing or considering `structlog`, this approach
offers a structured way to include contextual data while keeping `structlog` as
user-side configuration rather than a runtime dependency of this library.
Applications should either configure a custom processor that reads
`correlation_id_var` and `user_id_var` directly, or add bridging middleware
that binds those values with `structlog.contextvars.bind_contextvars()` before
`merge_contextvars()` runs.

### 3.5. Downstream propagation strategies

To maintain traceability across service boundaries, the correlation ID must be
propagated to any downstream services called during the request. This includes
HTTP requests to other microservices and tasks enqueued to Celery workers.

#### 3.5.1. Propagating to HTTP services with `httpx`

When making outgoing HTTP calls using the `httpx` library, the correlation ID
(retrieved from `correlation_id_var.get()`) should be added as a header (e.g.,
`X-Correlation-ID`) to the request. Several methods can achieve this:

##### 3.5.1.1. Injecting correlation ID into outgoing request headers

This is the core requirement for `httpx` propagation. The ID, once retrieved
from `contextvars`, needs to be included in the `headers` argument of `httpx`
request methods.

##### 3.5.1.2. Method 1: `httpx.Client` configuration

If a single `httpx.Client` instance is reused for multiple requests, its
`headers` attribute can be configured with default headers.[^22] However, since
the correlation ID is request-specific, setting it directly as a static default
header on a long-lived client is not suitable. Instead, `httpx.Client` event
hooks (`event_hooks={'request': [hook_func]}`) could be used. The `hook_func`
would retrieve the ID from `contextvars` and add it to `request.headers`. This
approach centralizes the logic if client instances are managed.

##### 3.5.1.3. Method 2: Custom `httpx` transport

For more fine-grained control or when client instances are not centrally
managed, a custom `httpx.Transport` can be created.[^23] A class subclassing
`httpx.BaseTransport` (for synchronous clients) or `httpx.AsyncBaseTransport`
(for asynchronous clients) can override the `handle_request` (or
`handle_async_request`) method. Within this method, it would retrieve the
correlation ID from `contextvars` and add it to the `request.headers` before
forwarding the request to the underlying transport. This encapsulates the logic
cleanly.

```python
# Example concept for a custom transport
class CorrelationIDTransport(httpx.BaseTransport):
    def __init__(self, wrapped_transport: httpx.BaseTransport):
        self._wrapped_transport = wrapped_transport

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        cid = correlation_id_var.get()
        if cid:
            request.headers["X-Correlation-ID"] = cid
        return self._wrapped_transport.handle_request(request)
```

##### 3.5.1.4. Method 3: Manual header injection or wrapper function

The most straightforward method is to manually retrieve the ID from
`contextvars` and add it to the `headers` dictionary for each `httpx` call
(e.g., `httpx.get(url, headers={'X-Correlation-ID': cid, ...})`). While simple,
this is prone to being forgotten and adds boilerplate.

A more robust and practical approach is to create a small wrapper function
around `httpx.request` (or specific methods like `httpx.get`, `httpx.post`).
This wrapper would:

1. Accept the standard `httpx` arguments.
2. Retrieve the correlation ID from `correlation_id_var.get()`.
3. If the ID exists, add it to the `headers` dictionary (creating or updating
   it).
4. Call the underlying `httpx` function with the modified arguments. This
   approach balances encapsulation with ease of use and is less intrusive than
   a full custom transport if only header modification is needed.

The choice of method depends on the application's `httpx` usage patterns. For
applications with centrally managed `httpx.Client` instances, event hooks or a
custom transport applied to the client are good choices. For more ad-hoc usage
of `httpx` functions, a wrapper function provides a good combination of
convenience and reliability.

#### 3.5.2. Propagating to Celery tasks

Celery tasks operate asynchronously, often in separate processes or machines.
Propagating the correlation ID to Celery tasks is crucial for end-to-end
tracing.

##### 3.5.2.1. Leveraging Celery's native `correlation_id`

Celery's message protocol includes a dedicated `correlation_id` field in the
message properties.[^24] The objective is to populate this field with the
correlation ID from the current web request when a task is initiated.

##### 3.5.2.2. Method 1: Using `before_task_publish` signal

Celery provides a `before_task_publish` signal that is dispatched just before a
task message is sent to the broker.[^25] A handler can be connected to this
signal. Inside the handler:

1. Retrieve the correlation ID from `correlation_id_var.get()`.
2. If an ID is present, update the task message's properties to include it. The
   signal handler receives arguments like `body`, `exchange`, `routing_key`,
   `headers`, and `properties`. The `properties` dictionary can be modified to
   set `properties['correlation_id'] = cid`.[^25]

The package provides a publish receiver for this signal. Call
`configure_celery_correlation(app)` in each publisher and worker process to
connect it with the worker receivers. This is the recommended activation path;
the supported lower-level receiver remains available for custom signal wiring.
See
[the Celery configuration helper](#a10-celery-configuration-helper-task-423)
for the registration contract.

##### 3.5.2.3. Method 2: Custom Celery `Task` base class

Alternatively, a custom base class inheriting from `celery.Task` can be
created.[^27] This base class can override `apply_async` to retrieve the
correlation ID from `contextvars` and inject it into the task options
(specifically `correlation_id=cid`) before calling the superclass method. All
application tasks would then inherit from this custom base class. This
encapsulates the behaviour but requires modifying task definitions.

##### 3.5.2.4. Accessing correlation ID within the Celery task worker

Once a task message with a correlation_id is received by a Celery worker, the
ID is available in the task's request context as `task.request.correlation_id`.

The implemented library integration uses Celery's `task_prerun` and
`task_postrun` signals in `src/falcon_correlate/celery.py` to bridge that
request value into `falcon_correlate.correlation_id_var`.[^25]

To make this ID available for logging within the task's execution (and for any
further downstream calls made by the task), a `task_prerun` signal handler is
used. This signal is dispatched before a task is executed by a worker. The
handler:

1. Retrieve `task.request.correlation_id`.
2. For a non-empty string, call `correlation_id_var.set(...)` and push the
   returned reset token onto an internal `_celery_context_tokens` `ContextVar`
   stack.
3. For a missing, empty, or non-string ID, push a `None` placeholder and leave
   the correlation context unchanged.

A corresponding `task_postrun` signal handler pops exactly one stack entry. A
reset token restores the prior context with `correlation_id_var.reset(token)`;
a placeholder leaves the context unchanged. A stack is required here so nested
worker execution unwinds in last-in, first-out (LIFO) order, and one entry per
setup keeps each nested task's cleanup paired with its own setup. Reset tokens
are required here; bluntly assigning `None` would lose any pre-existing ambient
value already present in the worker execution context.

This end-to-end flow ensures that:

1. The correlation ID from the web request is embedded in the Celery task
   message.
2. The Celery worker extracts this ID and establishes it in its own execution
   context using `contextvars`.
3. Logging within the Celery task (if configured with the same
   `ContextualLogFilter`) will automatically include the correct correlation
   ID. This provides seamless traceability from the initial web request through
   to asynchronous task execution. The `asgi-correlation-id` documentation also
   alludes to tracing IDs across Celery workers.[^2]

#### Table: Comparison of propagation methods

| System   | Method                       | Pros                                                                | Cons                                                                      | Recommended For                                                                   |
| -------- | ---------------------------- | ------------------------------------------------------------------- | ------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| `httpx`  | Client Event Hooks           | Centralized logic for reused `Client` instances.                    | Correlation ID is request-specific, hook needs access to `contextvars`.   | Applications with well-managed, request-scoped or short-lived `Client` instances. |
| `httpx`  | Custom Transport             | Cleanly encapsulates logic; transparent to calling code.            | More boilerplate than simple injection; might be overkill for one header. | Scenarios requiring uniform header injection across many calls or complex logic.  |
| `httpx`  | Wrapper Function             | Good balance of encapsulation and flexibility; easy to use.         | Requires developer discipline to consistently use the wrapper.            | Most common use cases, providing a simple and explicit way to add the header.     |
| `Celery` | `before_task_publish` Signal | Idiomatic Celery approach; modifies the actual message; global.     | Affects all tasks (can filter by `sender` argument if needed).            | **Generally recommended** for most Celery integration scenarios.                  |
| `Celery` | Custom `Task` Base Class     | Behaviour encapsulated with task definition; good for shared logic. | Requires modifying all task definitions to inherit from the custom base.  | Applications where tasks already share a custom base class for other reasons.     |

*Table 2: Comparison of propagation methods for httpx and Celery.*

### 3.6. Security and operational considerations

#### 3.6.1. Validating and sanitizing incoming correlation IDs

Reiterating the importance of validation, even if an incoming ID is from a
trusted source, it's good practice to ensure it meets expected formats (e.g.,
UUID structure). If the "trusted source" check fails and a new ID is generated,
logging the attempted (and rejected) incoming ID might be useful for security
auditing. Validation can prevent issues like overly long IDs or potentially
malicious content from being processed or logged if not properly handled by all
downstream systems.

A trusted source only establishes that the peer is allowed to supply an ID; it
says nothing about the content of that ID. An accepted value may still contain
control characters, including line breaks. Rendering is therefore the safety
boundary: `ContextualLogFormatter` escapes those characters rather than
depending on the validator to reject them. This keeps the raw value available
for propagation while ensuring one record produces one plaintext line.

#### 3.6.2. Implications of trusted source logic

The list of trusted IP addresses or subnets must be carefully configured and
maintained. An overly permissive list could lead to the acceptance of
correlation IDs from untrusted or malicious sources, potentially allowing an
attacker to inject misleading IDs or attempt to link unrelated requests.
Conversely, an overly restrictive list might cause the system to unnecessarily
regenerate IDs for legitimate internal traffic, breaking the trace. Regular
audits of this configuration are advisable.

#### 3.6.3. Performance impact

The performance overhead of the correlation ID middleware should generally be
negligible.

- **Header parsing:** Accessing request headers is a standard operation.
- **IP address checking:** Comparing `req.remote_addr` against a list of
  trusted IPs is fast, especially if the list is small or implemented
  efficiently (e.g., using a set for lookups).
- **UUIDv7 generation:** Modern UUID generation libraries are highly optimized.
- **`contextvars` access:** `ContextVar.get()` and `ContextVar.set()` are
  designed to be efficient. `copy_context()` is O(1).[^17]
- **Logging filter:** Adding attributes to a `LogRecord` is a lightweight
  operation.

The cumulative impact on request latency should be minimal, typically in the
sub-millisecond range.

#### 3.6.4. Error handling within the middleware

The middleware itself must be robust. If an unexpected error occurs within the
middleware (e.g., a misconfigured UUID generator fails, though highly unlikely
for reputable libraries), it should not cause the entire request to fail
catastrophically. Falcon's middleware exception handling mechanisms can be
leveraged.[^11] If an exception is raised in `process_request`, Falcon will
attempt to find a registered error handler. The middleware should ideally log
its own errors and fall back to a state where the request can proceed, perhaps
without a correlation ID or with a default placeholder, rather than halting
processing.

## 4. Implementation guidance and examples

This section provides illustrative code snippets for the key components of the
Falcon correlation ID middleware. These examples assume a Falcon WSGI
application for simplicity, but adaptations for ASGI would primarily involve
`async` methods and type hints.

The canonical quickstart tutorial is backed by runnable source files under
`examples/quickstart/`. Its Markdown snippets are compared with those source
regions by an AST-based drift guard, as recorded in
[ADR-002: tested documentation examples](adrs/adr-0002-tested-documentation-examples.md).

### 4.1. Core middleware code snippet (Falcon WSGI)

The following illustrative pseudocode expands the request and response
lifecycle for clarity. The implementation places these operations in
`_CorrelationIDMiddlewareBase` helpers; both WSGI and ASGI middleware use that
shared lifecycle. Logging context details are abbreviated here.

```python
import contextvars
import ipaddress
import logging
import uuid

from .middleware_utils import (
    CORRELATION_ID_RESET_TOKEN_ATTR as _CORRELATION_ID_RESET_TOKEN_ATTR,
)

logger = logging.getLogger("falcon_correlate.middleware")

# These variables are defined globally or in an appropriate module.
correlation_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "correlation_id", default=None
)
# Authentication middleware or application code owns this variable and its
# lifecycle. This middleware does not set or reset it.
user_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "user_id", default=None
)


def default_uuid7_generator() -> str:
    # Replace this UUIDv4 placeholder with the configured UUIDv7 generator.
    return uuid.uuid4().hex


class _CorrelationIDMiddlewareBase:
    def _is_trusted_source(self, remote_addr: str | None) -> bool:
        if not remote_addr:
            return False
        try:
            address = ipaddress.ip_address(remote_addr)
        except ValueError:
            return False
        return any(address in network for network in self._config._parsed_networks)

    def _is_valid_id(self, value: str) -> bool:
        if self._config.validator is None:
            return True
        try:
            return self._config.validator(value)
        except Exception:
            logger.warning(
                "Validator raised an exception for correlation ID, treating as invalid",
                exc_info=True,
            )
            return False

    def _can_accept_incoming_id(self, req, incoming: str) -> bool:
        if not self._is_trusted_source(req.remote_addr):
            return False
        if self._is_valid_id(incoming):
            return True
        logger.debug(
            "Correlation ID failed validation, generating new ID",
            extra={"header_name": self._config.header_name},
        )
        return False

    def _resolve_correlation_id(self, req) -> str:
        incoming = self._get_incoming_header_value(req)
        if incoming is not None and self._can_accept_incoming_id(req, incoming):
            return incoming
        return self._config.generator()

    def _store_request_correlation_id(self, req, correlation_id: str) -> None:
        req.context.correlation_id = correlation_id
        reset_token = self._correlation_id_var.set(correlation_id)
        setattr(req.context, _CORRELATION_ID_RESET_TOKEN_ATTR, reset_token)

    def _process_request(self, req) -> None:
        correlation_id = self._resolve_correlation_id(req)
        self._store_request_correlation_id(req, correlation_id)

        # Authentication middleware or application code owns user_id_var.
        # This middleware does not set it or reset it during response cleanup.

    def _echo_correlation_id_header(self, req, resp) -> None:
        if not self._config.echo_header_in_response:
            logger.debug("Correlation ID response header echo disabled")
            return

        correlation_id = getattr(req.context, "correlation_id", None)
        if correlation_id is None:
            logger.debug("Correlation ID response header echo skipped; ID absent")
            return

        try:
            resp.set_header(self._config.header_name, correlation_id)
        except Exception:
            logger.warning(
                "Failed to echo correlation ID response header",
                exc_info=True,
            )
            raise

    def _reset_correlation_id_context(self, req, token: object) -> None:
        setattr(req.context, _CORRELATION_ID_RESET_TOKEN_ATTR, None)

        if not isinstance(token, contextvars.Token):
            return
        if token.var is not self._correlation_id_var:
            logger.debug("Ignoring mismatched correlation ID reset token")
            return

        try:
            self._correlation_id_var.reset(token)
        except ValueError:
            logger.debug("Ignoring invalid correlation ID reset token", exc_info=True)

    def _process_response(self, req, resp) -> None:
        token = getattr(req.context, _CORRELATION_ID_RESET_TOKEN_ATTR, None)
        try:
            if (
                isinstance(token, contextvars.Token)
                and token.var is self._correlation_id_var
            ):
                self._echo_correlation_id_header(req, resp)
            else:
                logger.debug(
                    "Correlation ID response header echo skipped; "
                    "middleware token absent"
                )
        finally:
            self._reset_correlation_id_context(req, token)
```

The response-header echo precedes cleanup, and resetting with its saved token
restores the previous ambient value, which need not be `None`. Both WSGI and
ASGI hooks share this lifecycle. The request-local token rationale appears in
[Appendix A.3](#a3-context-variable-lifecycle-management-task-242).

**Screen reader caption:** Sequence diagram showing Falcon invoking the shared
middleware's request hook, which resolves an ID without writing request or
`ContextVar` state, then stores the ID on `req.context`, sets
`correlation_id_var`, and saves its token on `req.context`. During response
processing, a middleware-owned token enables the echo helper; it writes the
resolved ID only when echo is enabled and the ID is not `None`. The `finally`
path clears the request token and resets the context variable only for a token
owned by this middleware before any header error propagates to Falcon.

```mermaid
sequenceDiagram
    participant Falcon
    participant Middleware as _CorrelationIDMiddlewareBase
    participant Request as req.context
    participant Context as correlation_id_var
    participant Response as resp

    Falcon->>Middleware: _process_request(req)
    Middleware->>Middleware: _resolve_correlation_id(req)
    Middleware->>Request: read and strip incoming header
    alt incoming header is present
        Middleware->>Middleware: _can_accept_incoming_id(req, incoming)
        Middleware->>Middleware: check trust before validation
        alt source is trusted and validation succeeds
            Middleware->>Middleware: select incoming ID
        else source is untrusted or validation fails
            opt trusted source with invalid ID
                Middleware->>Middleware: log DEBUG rejection
            end
            Middleware->>Middleware: generate a new ID
        end
    else incoming header is missing or blank
        Middleware->>Middleware: generate a new ID
    end
    Note over Middleware: resolution makes no request or ContextVar writes
    Middleware->>Request: write context.correlation_id
    Middleware->>Context: set(correlation_id)
    Context-->>Middleware: token
    Middleware->>Request: store reset-token attribute
    Falcon->>Middleware: _process_response(req, resp)
    Middleware->>Request: read middleware-owned token
    alt token is an owned contextvars.Token
        Middleware->>Middleware: _echo_correlation_id_header(req, resp)
        alt echo is enabled
            alt req.context.correlation_id is not None
                Middleware->>Response: set_header(header_name, correlation_id)
                opt header write fails
                    Middleware->>Middleware: log warning and re-raise
                end
            else request ID is None
                Middleware->>Middleware: skip response-header echo
            end
        else echo is disabled
            Middleware->>Middleware: skip response-header echo
        end
    else token is absent, not a Token, or foreign
        Middleware->>Middleware: skip response-header echo
    end
    Note over Middleware: finally always runs
    Middleware->>Middleware: _reset_correlation_id_context(req, token)
    Middleware->>Request: clear token attribute first
    alt token is a contextvars.Token
        alt token.var is correlation_id_var
            Middleware->>Context: reset(token)
            opt reset raises ValueError
                Middleware->>Middleware: log at DEBUG and swallow ValueError
            end
        else token.var is foreign
            Middleware->>Middleware: skip context reset
        end
    else token is absent or not a Token
        Middleware->>Middleware: skip context reset
    end
    Middleware-->>Falcon: propagate header error if echo failed
```

### 4.2. `logging.Filter` implementation

```python
import logging

# Assumes correlation_id_var and user_id_var are accessible (e.g., imported)
# from .middleware import correlation_id_var, user_id_var  # Example import


class ContextualLogFilter(logging.Filter):
    def filter(self, record):
        record.correlation_id = correlation_id_var.get()
        record.user_id = user_id_var.get()  # Or a default like '-' if None
        return True


# Example logging configuration (simplified)
# import logging.config
# LOGGING_CONFIG = {
#     'version': 1,
#     'disable_existing_loggers': False,
#     'filters': {
#         'contextual_filter': {
#             '()': ContextualLogFilter,  # Path to your filter class
#     },
#     },
#     'formatters': {
#         'standard': {
#             'format': (
#                 '%(asctime)s [%(levelname)s][%(correlation_id)s]'
#                 '[%(user_id)s] %(name)s: %(message)s'
#             ),
#     },
#     },
#     'handlers': {
#         'console': {
#         'level': 'INFO',
#             'filters': ['contextual_filter'],
#             'class': 'logging.StreamHandler',
#             'formatter': 'standard'
#     },
#     },
#     'root': {
#         'handlers': ['console'],
#         'level': 'INFO',
#     },
# }
# logging.config.dictConfig(LOGGING_CONFIG)
```

### 4.3. Example: `httpx` header injection wrapper

```python
import httpx
from typing import Any, Mapping, Optional

# Assumes correlation_id_var is accessible
# from .middleware import correlation_id_var  # Example import


def client_request_with_correlation_id(
    method: str, url: str, **kwargs: Any
) -> httpx.Response:
    headers: Optional[Mapping[str, str]] = kwargs.pop("headers", {})
    if headers is None:  # Ensure headers is a mutable dict
        headers = {}
    else:  # Ensure it's mutable if passed as an immutable mapping
        headers = dict(headers)

    cid = correlation_id_var.get()
    if cid:
        # Using the same header name as configured in the middleware
        # This could also be made configurable for the client wrapper
        headers["X-Correlation-ID"] = cid

    return httpx.request(method, url, headers=headers, **kwargs)


async def async_client_request_with_correlation_id(
    method: str, url: str, **kwargs: Any
) -> httpx.Response:
    headers: Optional[Mapping[str, str]] = kwargs.pop("headers", {})
    if headers is None:
        headers = {}
    else:
        headers = dict(headers)

    cid = correlation_id_var.get()
    if cid:
        headers["X-Correlation-ID"] = cid

    async with httpx.AsyncClient() as client:  # Or use a shared client
        return await client.request(method, url, headers=headers, **kwargs)


# Usage:
# response = client_request_with_correlation_id(
#     'GET', 'https://api.example.com/data'
# )

# response = await async_client_request_with_correlation_id(
#     'POST', 'https://api.example.com/submit', json={...}
# )
```

### 4.4. Example: Celery signal integration setup

```python
from celery import Celery
from falcon_correlate import configure_celery_correlation

celery_app = configure_celery_correlation(
    Celery("myapp", broker="redis://localhost:6379/0")
)
```

This is the recommended setup for standard publisher and worker processes. For
custom signal wiring, `propagate_correlation_id_to_celery`,
`setup_correlation_id_in_worker`, and `clear_correlation_id_in_worker` remain
supported lower-level callbacks; see the
[advanced worker lifecycle documentation](users-guide.md#advanced-direct-worker-lifecycle-helpers).

### 4.5. Middleware configuration

The `CorrelationIDMiddleware` is instantiated and passed to the Falcon `App`
during its initialization.

```python
# Example: In your main application setup file (e.g., app.py)
# from .middleware import CorrelationIDMiddleware
# from .custom_uuid_gen import my_uuid7_generator  # If you have a custom generator
# from .validators import is_valid_uuid_any_version  # If you have a custom validator

# Configure trusted IPs (e.g., your load balancer, API gateway)
TRUSTED_IPS = ["10.0.0.1", "192.168.1.254"]

# Instantiate the middleware for WSGI
correlation_middleware = CorrelationIDMiddleware(
    header_name="X-MyCompany-Correlation-ID",  # Custom header name
    trusted_sources=TRUSTED_IPS,
    # generator=my_uuid7_generator,           # Custom generator
    # validator=is_valid_uuid_any_version,    # Custom validator
    echo_header_in_response=True,
)

# Create Falcon app with the middleware
# For WSGI:
# app = falcon.App(middleware=[correlation_middleware, ...other_middleware...])
# For ASGI:
# from .middleware import CorrelationIDMiddlewareASGI
# asgi_correlation_middleware = CorrelationIDMiddlewareASGI(config=correlation_middleware.config)
# app = falcon.asgi.App(middleware=[asgi_correlation_middleware, ...other_middleware...])
```

#### Table: Middleware configuration options

| Parameter Name            | Type                              | Default Value             | Description                                                                                                        |
| ------------------------- | --------------------------------- | ------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `header_name`             | `str`                             | `X-Correlation-ID`        | The HTTP header name to check for an incoming correlation ID and to use for the outgoing response header.          |
| `trusted_sources`         | `Iterable[str]`, optional         | `None` (empty set)        | A collection of IP addresses or subnets considered trusted. If `None` or empty, no sources are trusted by default. |
| `generator`               | `Callable[[], str]`               | `default_uuid7_generator` | A callable that returns a new string-based correlation ID (e.g., a UUIDv7).                                        |
| `validator`               | `Callable[[str], bool]`, optional | `None`                    | An optional callable that takes the incoming ID string and returns `True` if valid, `False` otherwise.             |
| `echo_header_in_response` | `bool`                            | `True`                    | If `True`, the determined correlation ID will be added to the specified header in the outgoing response.           |
| `metrics_recorder`        | `MetricsRecorder`, optional       | `None`                    | A synchronous callback that records bounded selection outcomes and source trust.                                   |

*Table 3: Middleware configuration options.*

### 4.6. Implementation notes

This section records design decisions made during implementation of the
configurable options (task 1.2.2).

#### 4.6.1. Keyword-only arguments

All constructor parameters are keyword-only (enforced via `*` in the function
signature). This design choice:

- Enforces explicit configuration, preventing positional argument mistakes
- Makes code self-documenting at the call site
- Allows future parameter additions without breaking existing code

#### 4.6.2. Internal storage of trusted_sources

The `trusted_sources` parameter accepts any `Iterable[str]` (list, tuple, set)
but is stored internally as a `frozenset[str]`. This provides:

- **Immutability**: Configuration cannot be accidentally modified after
  instantiation
- **O(1) lookup**: Membership testing during request processing is constant-time
- **Defensive copy**: Changes to the original sequence after middleware
  instantiation do not affect the middleware's trusted sources, protecting
  against accidental misconfiguration

#### 4.6.3. Default UUIDv7 generator implementation

The `default_uuid7_generator` function uses the standard library `uuid.uuid7()`
when available. If the runtime does not provide `uuid.uuid7()`, it falls back to
`uuid_utils.uuid7()` so UUIDv7 generation remains available. The generator
returns the UUID hex string representation to keep correlation IDs compact and
consistent. Custom generators remain supported via the `generator` parameter.

#### 4.6.4. Property-based attribute access

Configuration values are exposed via read-only properties rather than direct
attribute access. This ensures:

- Encapsulation of internal implementation details
- Consistent interface for subclasses (like `TrackingMiddleware`)
- Future flexibility to add computed properties if needed

#### 4.6.5. Header retrieval handling

Incoming correlation ID headers are read via `req.get_header` using the
configured header name. The middleware trims leading and trailing whitespace,
treats missing or empty values as absent, and stores the value on
`req.context.correlation_id` only when non-empty. This prevents empty
identifiers from entering the lifecycle while keeping generation and validation
logic isolated to later tasks.

#### 4.6.6. Trusted source IP/Classless Inter-Domain Routing (CIDR) matching

Trusted source matching is implemented using Python's standard library
`ipaddress` module. IP addresses and CIDR subnet notations provided in
`trusted_sources` are parsed at configuration time and stored as `IPv4Network`
or `IPv6Network` objects. This design choice:

- **Validates early**: Invalid IP/CIDR formats raise `ValueError` at
  instantiation, providing immediate feedback rather than runtime errors.
- **Optimizes lookups**: Pre-parsed network objects avoid reparsing
  trusted-source entries on every request; overall matching still scales with
  the number of configured networks.
- **Enforces correctness**: Using `strict=True` ensures CIDR notations specify
  network addresses (e.g., `10.0.0.0/24`) rather than host addresses with
  subnet masks (e.g., `10.0.0.5/24`), preventing common configuration mistakes.

The `_is_trusted_source()` method returns `False` for:

- `None` or empty `remote_addr` values
- Malformed IP addresses that cannot be parsed
- IP addresses not matching any configured trusted source

This defensive approach ensures that misconfigured or unexpected inputs never
accidentally grant trust. The `process_request` method sets
`req.context.correlation_id` to the incoming ID when the source is trusted.
When the source is untrusted or the header is missing, a new correlation ID is
generated using the configured generator.

#### 4.6.7. Generator invocation timing

The configured generator is called in `process_request()` when either:

- No correlation ID header is present (missing or whitespace-only)
- The request source is not trusted (incoming ID rejected)

This ensures every request receives a correlation ID for complete traceability.
The generator is called synchronously; async generator support will be added
with the ASGI middleware variant (task 5.1). Generated IDs are not validated
since the generator is trusted to produce valid output. Validation (task 2.3)
applies only to incoming IDs from external sources.

#### 4.6.8. ContextualLogFilter implementation

The `ContextualLogFilter` class is defined in `middleware_utils.py`, alongside
the context variables it reads (`correlation_id_var` and `user_id_var`), and is
re-exported through `middleware.py` and the package root for user-facing import
paths. This follows the project's convention of grouping by feature rather than
layer while keeping utility ownership separate from middleware hook classes.

The filter uses `"-"` as the placeholder string when a context variable is not
set (i.e. its value is `None`). This is safer than forwarding `None`, which
would render as `"None"` in `%(correlation_id)s` format expressions and could
be mistaken for a literal value. A dash is a conventional log placeholder that
clearly signals "not available".

The placeholder is stored in the module-level constant
`_MISSING_CONTEXT_PLACEHOLDER` to avoid magic strings. The underscore prefix
indicates an internal implementation detail.

The `filter` method uses an explicit `is not None` check rather than the `or`
operator to avoid replacing an empty string with the placeholder. While the
middleware never sets context variables to empty strings, the explicit check is
more defensively correct.

The `filter` method only sets `correlation_id` and `user_id` when the record
does not already carry those attributes.  Attributes attached by the caller
(e.g. via `extra=` or a `LoggerAdapter`) are preserved, preventing the filter
from clobbering explicit metadata that is especially useful for background jobs
and other non-request logging paths.  This "fill, don't overwrite" strategy is
implemented with a `hasattr` guard before each assignment.

The filter always returns `True`. It enriches records with contextual
attributes but never suppresses them, as specified in §3.4.1. It also leaves
the values unescaped, because the same record may feed structured sinks or
propagation code that need the raw text; escaping belongs to the plaintext
formatter described in §4.6.10.

#### 4.6.9. Recommended format string constant

The recommended format string from §3.4.2 is exposed as a public constant
`RECOMMENDED_LOG_FORMAT` in `middleware_utils.py` and re-exported through
`middleware.py` and the package root. Its value is:

```plaintext
%(asctime)s - [%(levelname)s] - [%(correlation_id)s] - [%(user_id)s] - %(name)s - %(message)s
```

The constant lets users `from falcon_correlate import RECOMMENDED_LOG_FORMAT`
and pass it directly to `ContextualLogFormatter` or embed it in a `dictConfig`
dictionary, eliminating copy-paste transcription errors. Pairing it with the
plain `logging.Formatter` would render the contextual fields verbatim and lose
the escaping described in §4.6.10. The constant follows the project's pattern
of defining module-level constants for shared values (e.g.
`DEFAULT_HEADER_NAME`, `_MISSING_CONTEXT_PLACEHOLDER`).

The `ContextualLogFilter` and `ContextualLogFormatter` class docstrings include
handler-level examples using the constant and a complete `dictConfig` example,
providing copy-pasteable configurations for the two most common logging setup
patterns.

#### 4.6.10. Copy-on-format escaping in `ContextualLogFormatter`

**Decision:** `ContextualLogFormatter` escapes control characters in the
`correlation_id` and `user_id` record attributes while formatting, operating on
a shallow copy of the `LogRecord` when a correlation field is rendered. The raw
values stay on the original record, in the context variables, and in every
propagation path.

Escaping at the output boundary is what makes the guarantee dependable. A
correlation ID is accepted from a trusted source, but trust applies to the
peer, not to the bytes of the header. A value such as
`abc\r\n2026-01-01 - [CRITICAL] - forged` would otherwise let a task producer
append fabricated lines to a plaintext log. Escaping when the text is rendered
covers values that reach the formatter through the context variables or through
explicit `extra=` metadata, and it does not require every caller to remember to
sanitize input.

The translation table is applied only to the two correlation fields:

| Input                                   | Rendered as |
| --------------------------------------- | ----------- |
| `\`                                     | `\\`        |
| carriage return                         | `\r`        |
| line feed                               | `\n`        |
| tab                                     | `\t`        |
| other C0 controls, DEL, and C1 controls | `\xNN`      |
| U+2028 LINE SEPARATOR                   | `\u2028`    |
| U+2029 PARAGRAPH SEPARATOR              | `\u2029`    |

Escaping the full C0, DEL, and C1 ranges also covers the vertical tab, form
feed, and separator characters that `str.splitlines()` treats as line
boundaries. Ordinary IDs contain none of these characters, so their output is
byte-identical to that of a stock `logging.Formatter`.

The escape is applied to the rendering selected by the format string. Text
conversions (`%s`, `%r`, `%a`, and template substitutions) escape their text,
`repr`, or `ascii` output, so a hostile custom `__repr__` cannot carry a line
break into a `%r` field. Numeric conversions keep their value because they
cannot emit control characters; an integer supplied through `extra=` therefore
keeps working with `%(user_id)d`. A non-text value whose selected rendering
contains a control character is escaped as text instead. The original object
stays on the record either way.

Percent and template styles are supported. The `%c` conversion is rejected at
construction because it renders an integer as an arbitrary character, including
when a legacy `h`, `l` or `L` length modifier precedes it. Brace style is
rejected because its format-spec language, including `:c` and custom
`__format__` implementations, can render text the formatter cannot intercept.
Escaped percent signs are skipped while scanning, so a literal `%(...)r` inside
`%%` cannot select the conversion for an active placeholder. A field with
repeated placeholders is accepted when every occurrence uses the same
conversion, or when all occurrences are numeric: numeric conversions pass the
original value through, so each placeholder applies its own conversion. Other
mixes are rejected because a single substituted value cannot render the field
two different ways. Rejecting a configuration is preferable to advertising a
boundary it cannot enforce.

Only fields that the format string renders are escaped. An unused metadata
attribute is left untouched, so an object whose `__str__` raises cannot break a
record that the stock formatter would emit.

The text that is checked is the text that is emitted. Text and representation
conversions return the already escaped rendering rather than the original
object, so a stateful `__str__` or `__repr__` cannot pass the check and then
return hostile text during the format operation.

The record is copied when either field is present, before fields are replaced;
only fields the format renders are replaced. `logging.Formatter.format` sets
`record.message`, `record.asctime`, and `record.exc_text` in place, so
formatting a copy prevents one handler's formatter from changing what another
handler, filter, or test observes, even when the format omits the field. A
record that carries neither field is formatted directly, avoiding a copy on
non-contextual paths.

A rendered correlation field absent from the record may be supplied by
`logging.Formatter` `defaults`. The formatter escapes that value on the copy,
so the mapping keeps its raw contents and a record value still takes
precedence. A default for a field the format does not render is left alone.
Field selection follows `logging.Formatter`: only `record.__dict__` entries
displace a default, so a slotted or class-level attribute does not. Escaped
values are written to the copy's `__dict__`, so a slot or descriptor cannot
divert them. The copy decision copies every `LogRecord` subclass and every exact
`LogRecord` that carries either field or receives a rendered one from
`defaults`. That avoids invoking custom attribute lookup and keeps
base-formatter writes off the original record, even when the format omits the
field.

Alternatives considered:

- **Validate at input only.** Rejecting control characters in the middleware
  would leave explicit `extra=` metadata and worker-supplied IDs unprotected,
  and would reject IDs that are safe in structured sinks.
- **Mutate the record in place.** Replacing the fields on the live record
  would work for one handler but leak escaped text to later handlers,
  propagation code, and any caller inspecting the record.
- **Escape every record attribute.** Message text and exception tracebacks are
  application-controlled and may legitimately span lines; escaping them would
  corrupt multi-line tracebacks and ordinary diagnostics.
- **Rely on a custom format specifier.** A `%`-style conversion would only
  protect format strings that opt in. The formatter must protect the
  recommended format and any user-supplied format string alike.

#### 4.6.11. Configuration factory ownership

The WSGI and ASGI middleware constructors retain their public individual
keyword options. `_CorrelationIDMiddlewareBase` first rejects a call that
supplies both `config` and individual options, then delegates individual
options to `CorrelationIDConfig.from_kwargs`. The factory accepts the typed
variadic signature `**kwargs: typ.Unpack[CorrelationIDConfigKwargs]`, validates
unknown keys, normalizes the values, and returns a validated configuration.
This keeps runtime keyword validation with the configuration factory while
preserving the middleware call interface.

#### 4.6.12. Pluggable selection metrics

`metrics_recorder` is an optional keyword-only configuration field that accepts
a synchronous callback. The shared request path classifies the incoming ID and
emits one immutable `CorrelationIDSelectionEvent` before invoking the fallback
generator. This keeps the selection event available if generation fails and
does not require the middleware to know which metrics backend is in use.

The event exposes the finite `IncomingIDOutcome` and `SourceTrust` enums plus a
bounded `header_name` label. The two allowlisted names are `X-Correlation-ID`
and `X-Request-ID`; every other configured header maps to `other`. It omits the
incoming ID and `remote_addr`, which prevents request data or arbitrary
configuration values from becoming high-cardinality metric labels. A recorder
can use `event.outcome.value`, `event.trust.value`, and `event.header_name`
with its own counter implementation. Since the callback is synchronous and ASGI
calls it on the event loop, it must remain quick and non-blocking.

The package root and `middleware.py` re-export the four public metrics symbols
for stable user imports. Internal modules and adapters should import metrics
symbols directly from `middleware_metrics.py`, so public re-exports do not
change module ownership or dependency direction.

Falsey validator results map to `rejected_invalid`. Exceptions from the
validator or from checking its result's truth value map to
`rejected_validator_error` and still produce one selection event.

Recorder exceptions are isolated from request processing. The middleware logs a
`WARNING` and ignores recorder failures, while preserving the selection result
and continuing to fallback generation or acceptance. This keeps metrics
optional and prevents backend failures from changing request behaviour.

#### 4.6.13. Falcon's fixed WSGI response-hook signature

**Decision:** Preserve Falcon's four-parameter `process_response` callback
signature, including `resource` and `req_succeeded`, even though this
middleware uses only `req` and `resp`. Keep the argument-count suppressions
local to the framework hook and retain their rationale and Issue #38 reference
beside the method. Falcon requires the full callback signature; observability
does not change it.

#### 4.6.14. Bound metric header labels

**Decision:** Keep `header_name` on `CorrelationIDSelectionEvent`, but
canonicalize it to `X-Correlation-ID` or `X-Request-ID`; map every other
configured value to `other`. The header is configuration rather than
request-controlled data, but user-defined configuration can still create
unbounded labels across deployments. This finite mapping preserves the two
common header distinctions without allowing arbitrary configuration to expand
metric cardinality. The outcome and trust enums remain the other event labels.

#### 4.6.15. Preserve concurrent response lifecycle coverage

**Decision:** Retain the concurrent response-header isolation example and
property test. They exercise the shared middleware's response echo and
request-local context cleanup under concurrent requests, which this
observability change must leave intact. The existing tests cover that
lifecycle, so this change does not duplicate their concurrency scenarios.

## 5. Conclusion and recommendations

This report has detailed the design for a comprehensive correlation ID
middleware for the Falcon web framework. The proposed solution addresses the
generation and retrieval of correlation IDs, their secure handling based on
trusted sources, integration into logging systems using `contextvars` and
`logging.Filter`, and strategies for propagation to downstream HTTP services via
`httpx` and asynchronous Celery tasks.

### 5.1. Summary of the proposed design

The core of the design is a Falcon middleware component that intercepts
requests to manage the correlation ID. It prioritizes incoming IDs from trusted
sources via a configurable header (e.g., `X-Correlation-ID`) and generates a
new UUIDv7 if necessary. UUIDv7 is chosen for its time-sortable properties,
aiding in log analysis and database indexing.

Contextual information, primarily the correlation ID and optionally a user ID,
is stored using Python's `contextvars` module, ensuring its availability
throughout the request lifecycle, including in asynchronous contexts. This
enables a custom `logging.Filter` to inject these IDs into all relevant log
records, which can then be included in log output via formatter configuration.
For applications using `structlog`, integration is even more seamless.

Downstream propagation to `httpx` clients can be achieved through various
methods, including client event hooks, custom transports, or wrapper functions,
ensuring the correlation ID is passed in headers. For Celery, the
`before_task_publish` signal is recommended to inject the ID into the task
message's standard `correlation_id` field. On the worker side, `task_prerun` and
`task_postrun` signals manage the lifecycle of the correlation ID within the
task's execution context, enabling consistent logging.

### 5.2. Best practices for deployment and usage

- **Middleware order:** The `CorrelationIDMiddleware` should generally be
  placed early in the middleware stack, but potentially after any middleware
  that might modify `req.remote_addr` (e.g., a proxy fixup middleware if not
  handled by the WSGI/ASGI server itself). It should ideally run after
  authentication middleware if it needs to rely on the user ID set by auth, or
  the auth middleware should set `user_id_var` itself.
- **Trusted source configuration:** Diligently configure and maintain the list
  of `trusted_sources`. This is critical for security and the integrity of
  correlation IDs.
- **Log aggregation:** To fully leverage correlation IDs, employ a centralized
  log aggregation system (e.g., ELK Stack, Splunk, Grafana Loki). This allows
  for efficient searching and filtering of logs across all services using the
  correlation ID.
- **Consistency:** Ensure all services within the distributed system adhere to
  the same correlation ID header name and propagation practices.
- **UUIDv7 library selection:** Carefully choose and vet the UUIDv7 generation
  library, especially for Python versions older than 3.14, ensuring it conforms
  to the latest specification.

### 5.3. Potential future enhancements

The proposed design provides a solid foundation. Future enhancements could
include:

- **Deeper distributed tracing integration:** Integrate more closely with
  distributed tracing standards and tools like OpenTelemetry. The correlation
  ID could serve as, or be linked to, a trace ID or span ID, providing a richer
  observability experience.[^1]
- **Advanced validation and transformation:** Implement more sophisticated
  validation rules for incoming IDs or allow for transformation of IDs if
  required by specific interoperability scenarios, similar to the `transformer`
  parameter in `asgi-correlation-id`.[^2]
- **Broader protocol support:** Extend automatic propagation capabilities to
  other inter-service communication protocols if used within the architecture
  (e.g., gRPC, message queues other than Celery's direct broker communication).
- **Dynamic trusted source configuration:** Allow the list of trusted sources
  to be updated dynamically without application restarts, perhaps by
  integrating with a configuration management system.

### 5.4. Packaging and release

The package is built with `uv_build` as one source distribution and one
platform-independent wheel. `uv build --out-dir dist` builds the sdist first
and then builds the wheel from it; pull-request CI verifies both files and
imports the wheel without optional Celery or HTTPX extras. The composite build
action follows the repository's `setup-uv` dependency updates and pins the
selected action to its full commit SHA.

PyPI validates Trove classifiers only at upload, so both CI and the release
check them first. `make lint` runs `scripts/check_package_metadata.py source`
against `pyproject.toml`. After the build, and before the artefact upload, the
composite build action runs `scripts/check_package_metadata.py dist` on the
sdist's `PKG-INFO` and the wheel's `METADATA`. In the release workflow, that
action runs in the `pure-wheel` job, which `attest` needs; `draft-release` and
`publish-pypi` both need `attest`. An unknown, deprecated or duplicate
classifier therefore fails the pull request, and the release before anything is
attested, drafted or uploaded. The developers' guide describes the commands in
[Prepare and publish](developers-guide.md#prepare-and-publish), and the
[ADR-005 addendum](adrs/adr-0005-attested-reconciled-release-pipeline.md#addendum-2026-12-05-classifier-check-before-upload)
records the decision.

The release workflow attests the distributions with Sigstore provenance and
publishes them to PyPI through Trusted Publishing. PyPI is the source of truth
for distribution bytes. The workflow creates or reuses a draft GitHub Release,
adds only assets it lacks using PyPI's bytes, verifies matching digests, and
publishes the release after reconciliation. Re-running the tag adds no
duplicate or replacement assets. The decision and required manual settings are
recorded in
[ADR-005: attested, reconciled release pipeline](adrs/adr-0005-attested-reconciled-release-pipeline.md).

The release CLI keeps its external command boundary in
`scripts/release_commands.py`, and `scripts/release_assets_cli.py` delegates to
it. `run_command(arguments, *, timeout=None)` executes a fixed argument vector
without a shell, captures both streams and accepts an optional keyword-only
timeout; most workflow commands leave it unset, while the distribution download
supplies `PYPI_DOWNLOAD_DEADLINE_SECONDS`. That 330-second deadline bounds the
whole download subprocess, including curl's own `--max-time` and
`--retry-max-time` limits, and is distinct from the per-command timeout other
callers may choose. Index-supplied URLs are passed to curl with `--globoff`, so
each denotes one literal HTTPS location. `require_success(result, command)`
turns a non-zero exit into a `ReleaseAssetError` carrying the captured
diagnostic. `download_pypi_file` translates `subprocess.TimeoutExpired` into a
`ReleaseAssetError` naming the deadline and URL, then verifies the advertised
SHA-256 digest before the reconciliation uploads any file. Operational detail,
including re-run behaviour, is recorded in the
[developers' guide](developers-guide.md#bounded-distribution-downloads).

### 5.5. Closing remarks

By implementing a robust correlation ID mechanism as outlined, developers can
significantly improve the observability, debuggability, and operational
manageability of Falcon-based applications, especially within complex,
distributed environments.

[^1]: Elastic APM trace and transaction ID correlation.
[^2]: asgi-correlation-id library documentation.
[^4]: SAP Concur API correlation ID header.
[^5]: Kong API Gateway request ID header.
[^6]: UUIDv7 specification and time-sortable properties.
[^7]: uuid6 library documentation.
[^9]: CrowdStrike Falcon API SDK (falconpy).
[^10]: CrowdStrike NG-SIEM correlation features.
[^11]: Falcon web framework middleware documentation.
[^13]: X-Forwarded-For header specification.
[^14]: Security considerations for X-Forwarded-For headers.
[^15]: Python 3.14 uuid.uuid7() addition.
[^16]: UUIDv7 library comparison discussions.
[^17]: Python contextvars module documentation.
[^18]: structlog contextvars integration.
[^19]: Python logging.Filter documentation.
[^22]: httpx Client headers configuration.
[^23]: httpx custom Transport documentation.
[^24]: Celery message protocol correlation_id field.
[^25]: Celery signals documentation.
[^27]: Celery custom Task base class documentation.

## Appendix A: Implementation Design Decisions

This appendix documents design decisions made during implementation of the
middleware.

### A.1. Middleware Skeleton (Task 1.2.1)

**Decision:** Implement the initial `CorrelationIDMiddleware` as a skeleton
with method stubs, deferring full functionality to subsequent tasks.

**Rationale:**

1. **Incremental development:** Following the roadmap structure allows for
   focused, testable increments. The skeleton establishes the class structure
   and interface before adding complex logic.

2. **WSGI-first approach:** The initial implementation targets WSGI applications
   using synchronous `process_request` and `process_response` methods. The ASGI
   variant with async methods is planned for task 5.1.

3. **Type safety:** Full type hints using `falcon.Request` and `falcon.Response`
   from Falcon's public API ensure type checker compatibility and IDE support.

4. **Test-driven development:** Unit tests and behaviour-driven development
   (BDD) behavioural tests are written alongside the skeleton to validate the
   interface before functionality is added.

**Files created:**

- `src/falcon_correlate/middleware.py` - Core middleware class
- `src/falcon_correlate/unittests/test_middleware.py` - Colocated unit tests
- `tests/bdd/middleware.feature` - BDD feature file
- `tests/bdd/test_middleware_steps.py` - BDD step definitions

**Interface:**

```python
class CorrelationIDMiddleware:
    def process_request(self, req: falcon.Request, resp: falcon.Response) -> None: ...

    def process_response(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        resource: object,
        req_succeeded: bool,
    ) -> None: ...
```

### A.2. Context Variable Definitions (Task 2.4.1)

**Decision:** Define `correlation_id_var` and `user_id_var` as module-level
`contextvars.ContextVar[str | None]` instances in `middleware.py`, with
`default=None`, and export them via `__init__.py` as part of the public API.

**Rationale:**

1. **Placement in `middleware.py`:** The design document (§3.3.1) specifies
   "At the module level where the middleware is defined." Co-locating the
   context variables with the middleware that will manage their lifecycle (task
   2.4.2) avoids circular imports and keeps the dependency graph simple.

2. **`default=None`:** Matches the design specification. A `None` default
   allows consumers to distinguish between "no correlation ID set" and a valid
   ID without risking `LookupError` exceptions from `ContextVar.get()`.

3. **Variable names (`"correlation_id"`, `"user_id"`):** Match the design
   specification exactly. These are the internal names passed to the
   `ContextVar` constructor and appear in debugging output.

4. **Public API export:** Both variables are included in `__all__` and
   importable from the package root (
   `from falcon_correlate import correlation_id_var, user_id_var`). This
   enables consumers — logging filters, downstream service clients, and
   application code — to access request-scoped data without coupling to Falcon's
    `req` object.

5. **Lifecycle deferred to task 2.4.2:** This task defines the variables
   only. Setting the correlation ID in `process_request` and resetting it in
   `process_response` is the responsibility of task 2.4.2. The `user_id_var` is
   intended for use by authentication middleware or application code; the
   correlation ID middleware does not set it.

**Files created/modified:**

- `src/falcon_correlate/middleware.py` — Added `import contextvars` and two
  `ContextVar` definitions.
- `src/falcon_correlate/__init__.py` — Added both variables to imports and
  `__all__`.
- `src/falcon_correlate/unittests/test_context_variables.py` — Unit tests.
- `tests/bdd/context_variables.feature` — BDD feature file.
- `tests/bdd/test_context_variables_steps.py` — BDD step definitions.

### A.3. Context variable lifecycle management (Task 2.4.2)

**Decision:** Manage `correlation_id_var` lifecycle inside middleware request
hooks by setting it in `process_request` and resetting it in `process_response`
using the `contextvars.Token` returned by `.set()`.

**Rationale:**

1. **Design-spec alignment:** Section §3.3.4 requires clearing context variables
   at end-of-request to prevent value leakage between requests.

2. **Request-scoped token storage:** The reset token is stored on
   `req.context` (private attribute `_correlation_id_reset_token`) rather than
   on middleware instance state. Middleware instances are reused across
   requests, so request-scoped token storage avoids cross-request races in
   concurrent execution.

3. **Failure-path cleanup:** `process_response` resets the context variable
   regardless of `req_succeeded`. This ensures cleanup also runs when request
   processing fails.

4. **Idempotence guard:** After reset, token storage is set to `None` to avoid
   accidental double-reset if response cleanup is re-entered.

5. **Scope control:** Task 2.4.2 manages only `correlation_id_var`. The
   `user_id_var` lifecycle remains the responsibility of authentication or
   application code.

**Files created/modified:**

- `src/falcon_correlate/middleware.py` — Added contextvar set/token-store in
  `process_request` and token-based reset in `process_response`.
- `src/falcon_correlate/unittests/test_contextvar_lifecycle.py` — Unit tests
  for set/reset, failure-path cleanup, missing-token safety, and concurrent
  isolation.
- `tests/bdd/contextvar_lifecycle.feature` — Behavioural scenarios for
  in-request visibility, post-response cleanup, and concurrent isolation.
- `tests/bdd/test_contextvar_lifecycle_steps.py` — BDD step definitions for
  lifecycle behaviour.

### A.4. req.context integration (Task 2.4.3)

**Decision:** Copy the correlation ID to `req.context.correlation_id` in
`process_request`, providing dual access alongside `correlation_id_var.get()`.
No additional production code was required because the assignment was already
present at line 529 of `middleware.py`; this task adds dedicated tests and
documentation.

**Rationale:**

1. **Design-spec alignment:** Section §3.3.3 recommends using `contextvars`
   as the primary authoritative store while also copying values into
   `req.context` for convenience. The middleware sets both in `process_request`
   (lines 529-530 of `middleware.py`).

2. **No additional lifecycle management needed:**
   `req.context.correlation_id` is inherently request-scoped because
   `req.context` is a per-request object managed by Falcon. Unlike
   `correlation_id_var`, it does not require explicit cleanup in
   `process_response`.

3. **Parity guarantee:** Both access methods return the same value because
   the middleware sets them from the same `correlation_id` variable in a single
   code path. This is validated by dedicated unit and BDD tests.

4. **Usage guidance:** `req.context.correlation_id` is preferred within
   Falcon responders and hooks where `req` is available.
   `correlation_id_var.get()` is preferred in library code, logging filters,
   and downstream service clients where `req` is not accessible.

**Files created/modified:**

- `src/falcon_correlate/unittests/test_req_context_integration.py` — Unit
  tests for dual-access parity across all correlation ID selection paths and
  concurrent requests.
- `tests/bdd/req_context_integration.feature` — BDD scenarios for req.context
  access parity.
- `tests/bdd/test_req_context_integration_steps.py` — BDD step definitions.
- `docs/users-guide.md` — Added dual-access guidance section and updated
  current status.

### A.5. Structlog integration pattern (Task 3.2.1)

**Decision:** Document structlog integration as user-side code (a custom
processor function and an alternative `bind_contextvars` bridging middleware),
with no new library code added.

**Finding:** The design document section 3.4.3 states that context variables
set by the middleware "would be automatically picked up if `merge_contextvars`
is in the processor chain." Investigation during implementation revealed this
is inaccurate: `structlog.contextvars.merge_contextvars()` only reads
`ContextVar` instances whose internal name starts with the prefix
`"structlog_"`, which is set by `structlog.contextvars.bind_contextvars()`. The
library's `correlation_id_var` (name `"correlation_id"`) and `user_id_var` (name
`"user_id"`) are not prefixed and are therefore invisible to
`merge_contextvars`.

**Rationale:**

1. **Two bridging approaches documented:** A custom structlog processor
   (recommended) that reads from `correlation_id_var` and `user_id_var`
   directly, and an alternative Falcon middleware that calls
   `structlog.contextvars.bind_contextvars()` to bridge the values. The custom
   processor is preferred because it is a "configure once" solution that
   requires no per-request middleware calls.

2. **No library code added:** The bridging code is trivial (~6 lines) and
   belongs in user configuration, not the library. Adding a processor to the
   library would create a runtime import path that touches `structlog`, which
   is not a runtime dependency. The documentation-only approach keeps the
   dependency surface clean.

3. **`setdefault` pattern:** The custom processor uses
   `event_dict.setdefault()` to avoid overwriting values explicitly bound by
   the caller, consistent with the "fill, don't overwrite" pattern used by
   `ContextualLogFilter` (see §4.6.8).

4. **Dev dependency only:** `structlog` is added to the dev dependency group
   for running validation tests. It is not a runtime dependency.

**Files created/modified:**

- `src/falcon_correlate/unittests/test_structlog_integration.py` — Unit tests
  validating the custom processor approach, the `bind_contextvars` approach,
  and a negative test proving the `merge_contextvars` limitation.
- `tests/bdd/structlog_integration.feature` — BDD scenarios for structlog
  integration.
- `tests/bdd/test_structlog_integration_steps.py` — BDD step definitions.
- `docs/users-guide.md` — Added "Structlog integration" section and updated
  current status.

### A.6. httpx wrapper functions (Task 4.1.1)

**Decision:** Create `request_with_correlation_id` and
`async_request_with_correlation_id` wrapper functions in a new module
`src/falcon_correlate/httpx.py`, with `httpx` as an optional dependency
imported lazily at call time.

**Rationale:**

1. **Separate module:** HTTPX propagation is a distinct feature domain from
   the Falcon middleware and logging filter. The adapter reads the
   request-scoped context from `middleware_utils.py`. A dedicated `httpx.py`
   module follows the "group by feature, not layer" convention and isolates the
   optional dependency.

2. **Lazy imports:** Each wrapper function performs
   `import httpx as _httpx` inside its body. The module itself can be imported
   (and re-exported from `__init__.py`) without `httpx` installed. Users who do
   not need httpx propagation pay no import cost. An `ImportError` is raised
   only when a wrapper function is actually called without `httpx` installed.
   This mirrors the structlog pattern where the library provides documentation
   and test validation, but defers the actual import to the consumer.

3. **`_prepare_headers` helper:** The header preparation logic is identical
   between the sync and async variants. It accepts a read-only keyword-argument
   mapping and returns new `httpx.Headers` plus a shallow copy of the request
   arguments without `headers`. It preserves repeated header entries and does
   not mutate the input mapping or caller-supplied header object. Extracting it
   into a private `_prepare_headers` function eliminates duplication and keeps
   both public functions focused on their `httpx` call semantics.

4. **`DEFAULT_HEADER_NAME` constant:** The wrapper imports
   `DEFAULT_HEADER_NAME` from `middleware_config.py` rather than hardcoding
   `"X-Correlation-ID"`, keeping the header name in sync with the middleware
   default. `middleware.py` re-exports the constant for backward compatibility.

5. **Function names:** The roadmap names `request_with_correlation_id` and
   `async_request_with_correlation_id` were used rather than the design
   document's `client_request_with_correlation_id` and
   `async_client_request_with_correlation_id`. The roadmap represents the
   accepted requirements; the design document names are illustrative examples.

**Files created/modified:**

- `src/falcon_correlate/httpx.py` — New module with wrapper functions and
  `_prepare_headers` helper.
- `src/falcon_correlate/__init__.py` — Added imports and `__all__` entries
  for both wrapper functions.
- `src/falcon_correlate/unittests/test_httpx_wrapper*.py` — Unit tests
  covering wrapper header preparation, sync and async calls, keyword
  forwarding, and exports.
- `tests/bdd/httpx_propagation.feature` — BDD workflows from inbound Falcon
  middleware dispatch to the outbound wrapper call.
- `tests/bdd/test_httpx_propagation_steps.py` — BDD step definitions.
- `docs/users-guide.md` — Added "httpx propagation" section and updated
  current status.
- `pyproject.toml` — Added `httpx` to dev dependency group.

The BDD scenarios own middleware-to-outbound workflows; the unit modules own
wrapper mechanics, including in-process HTTPX transport boundaries. The
generated header-pair property in the wrapper header unit module checks
duplicate preservation and caller ownership during preparation. See the
[test suite ownership policy](developers-guide.md#test-suite-ownership).

### A.7. httpx custom transport classes (Task 4.1.2)

**Decision:** Add `CorrelationIDTransport` and `AsyncCorrelationIDTransport` to
`src/falcon_correlate/httpx.py`, wrapping an existing `httpx` transport
instance and injecting the current correlation ID into each outgoing request
before delegation.

**Rationale:**

1. **Shared helper and policy:** The wrapper functions and the transport
   classes now share a single `_inject_correlation_id_header` helper. This
   keeps the "fill, do not overwrite" policy consistent across all `httpx`
   propagation paths.

2. **Optional dependency preserved:** The module still imports safely without
   `httpx` installed. Runtime availability is checked only when a wrapper is
   called or a transport is instantiated, preserving the optional integration
   contract established in Task 4.1.1.

3. **Transport composition over inheritance from concrete transports:** The new
   classes accept a wrapped `httpx.BaseTransport` or
   `httpx.AsyncBaseTransport`. This lets callers keep using standard transports
   such as `httpx.HTTPTransport()` and `httpx.AsyncHTTPTransport()` while
   adding correlation behaviour in a thin decorator layer.

4. **Caller-supplied header wins:** If the outgoing request already includes
   the configured correlation header, the transport classes leave it unchanged.
   This matches the wrapper-function contract and avoids surprising callers who
   intentionally override the propagated value.

5. **Lifecycle delegation required:** For `httpx 0.28.1`, the relevant public
   transport lifecycle hooks are `close()` and `aclose()`. The transport
   classes delegate these methods to the wrapped transport so client shutdown
   behaviour remains correct.

6. **Public package exports:** Both transport classes are re-exported from
   `falcon_correlate.__init__` and added to `__all__`, matching the existing
   ergonomics of the wrapper functions and making the transport API easy to
   discover.

**Files created/modified:**

- `src/falcon_correlate/httpx.py` — Added sync and async transport classes,
  the shared header-injection helper, and optional-dependency runtime checks.
- `src/falcon_correlate/__init__.py` — Re-exported the transport classes from
  the package root.
- `src/falcon_correlate/unittests/test_httpx_transport.py` — Unit tests for
  sync and async transport mechanics, request delegation, and lifecycle.
- `tests/bdd/httpx_transport.feature` — BDD workflows from inbound Falcon
  middleware dispatch through configured sync and async HTTPX clients.
- `tests/bdd/test_httpx_transport_steps.py` — BDD step definitions using
  recording transports without real networking.
- `docs/users-guide.md` — Documented when to choose wrapper functions versus
  transports and added sync and async transport configuration examples.

The BDD scenarios own middleware-to-outbound workflows; the unit modules own
transport mechanics. See the
[test suite ownership policy](developers-guide.md#test-suite-ownership).

The package-wide public API contract is owned by
`src/falcon_correlate/unittests/test_public_exports.py`, which asserts the
exact root `__all__` set, including HTTPX wrappers and transports. The
HTTPX-specific export assertions remain in `test_httpx_wrapper_exports.py` and
`test_httpx_transport.py`; the optional import boundary remains in
`test_optional_httpx_dependency.py`. See the
[test suite ownership policy](developers-guide.md#test-suite-ownership).

### A.8. Celery task publish signal handler (Task 4.2.1)

**Superseded by issue #48:** The import-time registration decision below is
historical. See A.10 for the current explicit-activation contract.

**Decision:** Add a dedicated optional-integration module at
`src/falcon_correlate/celery.py` that defines
`propagate_correlation_id_to_celery`. Calling
`configure_celery_correlation(app)` connects it to Celery's
`before_task_publish` signal.

**Rationale:**

1. **Feature isolation and import safety:** Keeping the implementation in its
   own module mirrors the existing `httpx` integration and preserves
   `import falcon_correlate` when Celery is not installed. Importing the
   package or module neither loads Celery nor mutates its global signal
   registry; configuration dynamically loads signals only when a caller opts in.

2. **Idempotent signal registration:** The signal connection uses a stable
   `dispatch_uid` (
   `falcon_correlate.celery.propagate_correlation_id_to_celery`) so module
   reloads do not create duplicate receivers.

3. **Ambient request value wins except for the RPC result backend:** Celery
   5.6.3 populates `properties["correlation_id"]` with the task ID before firing
    `before_task_publish`. The handler overwrites that value when
   `correlation_id_var` is set so request-to-task propagation works for the
   normal publish path, but it skips the overwrite when the active result
   backend is `rpc://`. Celery's RPC backend routes replies using
   `request.correlation_id or task_id`, so preserving the task-id correlation
   contract is required to keep `AsyncResult(task_id)` working in that mode.

4. **No-op when Celery does not provide mutable properties:** The implemented
   handler only mutates the publish state when Celery passes a mutable
   `properties` mapping. If `properties` is `None`, the handler returns without
   rebinding local variables that Celery would not observe.

5. **Public package export:** The handler and configuration helper are
   re-exported from `falcon_correlate.__init__` so consumers can discover the
   integration from the package root without triggering it.

**Files created/modified:**

- `pyproject.toml` — Added Celery as an optional extra and dev dependency.
- `uv.lock` — Recorded the resolved Celery dependency set used for local
  validation.
- `src/falcon_correlate/celery.py` — Added the publish signal handler and
  idempotent connection helper.
- `src/falcon_correlate/__init__.py` — Re-exported
  `propagate_correlation_id_to_celery` from the package root.
- `src/falcon_correlate/unittests/test_celery_publish_signal.py` — Added unit
  coverage for handler behaviour, signal registration, and root export.
- `tests/bdd/celery_publish_signal.feature` — Added publish-path behavioural
  scenarios.
- `tests/bdd/test_celery_publish_signal_steps.py` — Added BDD steps that patch
  the Kombu publish boundary and assert the final broker correlation ID.
- `docs/users-guide.md` — Documented installation, explicit registration, and
  the publish-path overwrite policy.

### A.9. Celery worker signal handlers (Task 4.2.2)

**Superseded by issue #48:** The import-time registration decision below is
historical. See A.10 for the current explicit-activation contract.

**Decision:** Define `setup_correlation_id_in_worker` and
`clear_correlation_id_in_worker` in the internal
`src/falcon_correlate/_celery_worker_signals.py` module, re-export them from
`src/falcon_correlate/celery.py`, and register them through
`configure_celery_correlation(app)` with Celery's `task_prerun` and
`task_postrun` signals.

Both worker helpers remain public package-root exports and supported
lower-level callbacks. `configure_celery_correlation(app)` is the recommended
activation API for standard setup; direct connection is available when a
consumer manages custom signal wiring.

The internal worker module owns the receiver implementations and context-local
token stack. It imports no Celery symbols and connects no signals; `celery.py`
owns activation and public adapter exports. The token stack remains private to
the worker module, while consumers import the supported helpers from the
package root.

**Rationale:**

1. **Worker context uses the same `ContextVar`:** Reusing
   `correlation_id_var` keeps worker logging and downstream propagation aligned
   with Falcon request handling and the publish-path Celery integration.

2. **Paired stack entries preserve ambient state safely:** The implementation
   stores one entry per setup in an internal `_celery_context_tokens`
   `ContextVar` keyed by context name, with a LIFO stack for each propagated
   value. An accepted ID contributes a `ContextVar.set()` token; an unusable ID
   contributes a `None` placeholder without changing the correlation context.
   `task_postrun` pops exactly one entry, restoring the prior value with
   `reset(token)` only for a real token. This is safe even if the worker
   execution context already had an ambient correlation ID, and a nested task
   without an ID retains the enclosing task's ID until the enclosing cleanup
   runs.

3. **Registration stays idempotent:** Stable dispatch UIDs are used for both
   worker signals so repeated explicit configuration calls do not create
   duplicate receivers.

4. **Behavioural testing uses explicit task signal dispatch:** Celery eager
   execution fires `task_prerun` and `task_postrun`, but on Celery 5.6.3 it
   does not populate `task.request.correlation_id` from
   `task.apply(..., correlation_id=...)`. The behavioural test therefore uses a
   real Celery task object, an explicit request via `push_request()`, and real
   `task_prerun` / `task_postrun` signal dispatch to exercise the worker
   contract without requiring an external broker or long-running worker.

5. **Public package export:** The worker handlers are re-exported from
   `falcon_correlate.__init__` so the publish and worker integration surface is
   discoverable from the package root.

**Files created/modified:**

- `src/falcon_correlate/_celery_worker_signals.py` — Holds the worker setup and
  cleanup receivers and their private context-local token stack.
- `src/falcon_correlate/celery.py` — Re-exports the worker receivers and owns
  worker signal registration.
- `src/falcon_correlate/__init__.py` — Re-exported
  `setup_correlation_id_in_worker` and `clear_correlation_id_in_worker`.
- `src/falcon_correlate/unittests/test_celery_worker_signal.py` — Added unit
  coverage for setup, cleanup, idempotent registration, and package exports.
- `tests/bdd/celery_worker_signal.feature` — Added worker lifecycle
  behavioural coverage.
- `tests/bdd/test_celery_worker_signal_steps.py` — Added a signal-driven worker
  boundary using a real Celery task request.
- `docs/users-guide.md` — Documented worker-side availability and cleanup of
  `correlation_id_var` inside tasks.

### A.10. Celery configuration helper (Task 4.2.3)

**Decision:** Add `configure_celery_correlation(app)` to
`src/falcon_correlate/celery.py`, re-export it from `falcon_correlate`, and
make it the recommended entry point for package-managed Celery signal
registration. The public receiver functions remain supported lower-level
callbacks for consumers who manage custom signal wiring.

**Rationale:**

1. **Load-bearing application setup without a second registration model:**
   Celery's signals remain process-global in the integration used here. The
   helper wraps the configured app's `send_task` method without accessing its
   lazy result backend. An eligible publish inspects and, when successful,
   caches a definite backend verdict internally, so explicit activation has a
   concrete per-app effect without freezing Celery configuration or duplicating
   signal registration logic.

2. **Explicit activation:** Import-time registration was removed in version
   0.2.0. This breaking change avoids Celery's import cost and implicit
   mutation of its process-global signal registry in processes that never use
   Celery. Importing `falcon_correlate` leaves Celery signals untouched; each
   publisher and worker process using the standard integration must call
   `configure_celery_correlation(app)` to activate propagation. Consumers who
   manually connect the public receivers manage that activation themselves.

3. **Correct and efficient publisher resolution:** `before_task_publish` carries
   a task name as `sender`, not the publishing app. Registry membership is not
   a safe proxy because `app.send_task()` can publish a task name registered on
   another app. Configuration wraps the app's `send_task` method and sets a
   context-local publisher identity only for the synchronous publish call. The
   handler then reads that app's cached verdict without resolving
   `celery.current_app`. Signals emitted without a configured publisher context
   retain the `current_app` fallback.

4. **Unknown backend verdicts do not corrupt task results:** Backend inspection
   is deferred until an eligible publish has an ambient correlation ID and
   message properties, so setup can finish before Celery's lazy backend is
   accessed. If no verdict is cached, the first eligible publish attempts
   inspection. Missing backend attributes retain the defensive non-RPC result,
   but an exception from `backend.as_uri()` is treated as unknown and is not
   cached. While inspection remains inconclusive, the handler preserves
   Celery's task ID; a later successful inspection supplies and caches the
   definite verdict.

5. **Idempotence and application-factory ergonomics:** The helper delegates to
   a shared `_maybe_connect_celery_signals()` connector, which reuses stable
   dispatch UIDs for `before_task_publish`, `task_prerun`, and `task_postrun`.
   Repeated calls leave exactly one integration receiver connected to each
   supported signal, and the helper returns the same app instance it receives.
   Consumers can write `celery_app = configure_celery_correlation(Celery(...))`
   without losing the concrete app object.

6. **Testing exercises real publish calls:** Unit and behavioural tests
   publish tasks through configured Celery apps and verify the broker
   properties, including cross-app `send_task()` and transient backend
   inspection failures.

7. **Testing proves the import boundary:** A clean-process regression test
   proves package import does not load Celery or register a receiver, then
   verifies that the helper registers all three handlers.

8. **Configuration outcomes are observable without adding an implicit
   health check:** Calls to `configure_celery_correlation(app)` emit one
   structured record for each distinct outcome observed for that app. Complete
   activation is logged at `INFO`; incomplete setup is logged at `WARNING`.
   Weak-reference state deduplicates repeated outcomes without retaining apps.
   These records report only explicit configuration attempts and cannot detect
   an omitted call. The application controls whether `INFO` records are visible.

   The `falcon_correlate.celery` logger uses the fields `operation`,
   `registration_state`, `before_task_publish_state`, `task_prerun_state`,
   `task_postrun_state`, `publisher_context_state`, and `backend_rpc_verdict`.
   The `operation` value is `configure_celery_correlation`. Registration is
   `active` or `incomplete`; signal states are `connected`,
   `celery_signals_unavailable`, `signal_missing`, `connect_not_callable`, or
   `receiver_rejected`; publisher-context states are `configured`,
   `send_task_unavailable`, or `assignment_rejected`. The activation record's
   backend verdict is always `unknown`, because inspection is deferred. An
   eligible publish caches a definite verdict internally when inspection
   succeeds; this does not update the activation record. Backend verdicts are
   `rpc`, `non_rpc`, or `unknown`, and `unknown` alone is not a registration
   failure. Records exclude app representations, backend URIs, credentials,
   payloads, correlation IDs, and user IDs.

9. **Testing isolates shared process-global state:** Celery's signal registry is
   process-global. Unit and behavioural tests disconnect the known receivers by
   dispatch UID before configuration, so receivers left by earlier tests cannot
   hide a broken public configuration path.

**Screen reader description:** The entity relationship diagram groups signals,
receivers, and dispatch UIDs by type. The three registration chains are:
`before_task_publish` registers `propagate_correlation_id_to_celery` with
`_BEFORE_TASK_PUBLISH_DISPATCH_UID`; `task_prerun` registers
`setup_correlation_id_in_worker` with `_TASK_PRERUN_DISPATCH_UID`; and
`task_postrun` registers `clear_correlation_id_in_worker` with
`_TASK_POSTRUN_DISPATCH_UID`.

```mermaid
erDiagram
    CELERY_SIGNAL ||--|| INTEGRATION_RECEIVER : registers
    INTEGRATION_RECEIVER ||--|| DISPATCH_UID : uses

    CELERY_SIGNAL {
        string before_task_publish
        string task_prerun
        string task_postrun
    }
    INTEGRATION_RECEIVER {
        string propagate_correlation_id_to_celery
        string setup_correlation_id_in_worker
        string clear_correlation_id_in_worker
    }
    DISPATCH_UID {
        string stable_identifier
    }
```

*Figure 3: The entity types and relationships used for Celery signal
registration.*

**Screen reader description:** The flowchart shows three registration chains:
`before_task_publish` registers `propagate_correlation_id_to_celery` with
`_BEFORE_TASK_PUBLISH_DISPATCH_UID`; `task_prerun` registers
`setup_correlation_id_in_worker` with `_TASK_PRERUN_DISPATCH_UID`; and
`task_postrun` registers `clear_correlation_id_in_worker` with
`_TASK_POSTRUN_DISPATCH_UID`.

```mermaid
flowchart LR
    Publish[before_task_publish] --> Propagate[propagate_correlation_id_to_celery]
    Propagate --> BeforeUid[_BEFORE_TASK_PUBLISH_DISPATCH_UID]

    Prerun[task_prerun] --> Setup[setup_correlation_id_in_worker]
    Setup --> PrerunUid[_TASK_PRERUN_DISPATCH_UID]

    Postrun[task_postrun] --> Clear[clear_correlation_id_in_worker]
    Clear --> PostrunUid[_TASK_POSTRUN_DISPATCH_UID]
```

*Figure 4: The three Celery signal, receiver, and dispatch UID chains.*

**Files created/modified:**

- `src/falcon_correlate/celery.py` — Added
  `configure_celery_correlation(app)`, the shared
  `_maybe_connect_celery_signals()` connector, the weak per-app backend cache,
  and context-local publisher identity around configured app `send_task()`
  calls.
- `src/falcon_correlate/__init__.py` — Re-exported
  `configure_celery_correlation` from the package root.
- `src/falcon_correlate/unittests/test_celery_configuration.py` — Added unit
  coverage for full-signal configuration, idempotence, return value, and root
  export.
- `src/falcon_correlate/unittests/test_celery_import_side_effects.py` — Added
  fresh-interpreter coverage that package and integration-module imports leave
  Celery signals untouched, then verifies explicit configuration and
  idempotence.
- `tests/bdd/celery_configuration.feature` — Added behavioural scenarios for
  explicit configuration of publish and worker propagation.
- `tests/bdd/test_celery_configuration_steps.py` — Added BDD steps that
  disconnect existing receivers and prove the public helper connects the
  publish and worker paths.
- `docs/users-guide.md` — Documented the explicit helper, return contract,
  idempotence, required activation in publisher and worker processes, and
  bounded activation diagnostics.
- `docs/developers-guide.md` — Documented the internal activation diagnostic
  boundary and its stable fields and outcomes.
- `src/falcon_correlate/celery_diagnostics.py` — Added private bounded outcome
  reporting and per-app weak-reference deduplication for explicit setup.
- `docs/roadmap.md` — Marked roadmap item 4.2.3 complete.

### A.11. Optional Celery integration validation (Task 4.2.4)

**Decision:** Keep Celery test modules guarded by pytest's module-level
`pytest.importorskip("celery")` mechanism and add an explicit missing-Celery
validation test that exercises pytest collection in a child process.

**Rationale:**

1. **The optional dependency contract is a collection contract:** Celery support
   is optional, so Celery-specific unit tests and Behaviour-Driven Development
   (BDD) step modules must report skips when Celery is absent instead of
   failing during collection. A subprocess pytest run validates the same path a
   developer sees when running the suite.

2. **The normal development environment still runs Celery coverage:** The
   development dependency group includes Celery so `make test` executes the
   publish, worker, and configuration tests normally. The missing-dependency
   validation therefore blocks Celery imports only inside the child process,
   leaving the shared virtual environment unchanged.

3. **Import safety remains part of the tested contract:** The validation also
   imports `falcon_correlate` and `falcon_correlate.celery` in separate child
   interpreters while Celery imports are blocked. This proves that applications
   which install the base package without the Celery extra can still import the
   library without one import masking the other through module caching.

   Issue #48 adds a separate fresh-interpreter regression test for the
   no-registration contract: imports leave Celery signals untouched until
   `configure_celery_correlation(app)` is called.

4. **No new runtime or test dependency is required:** The child process uses a
   temporary `sitecustomize.py` import hook to raise `ModuleNotFoundError` for
   `celery` and `celery.*` only. This avoids uninstalling Celery, adding a
   plugin, or creating a second dependency environment.

5. **All-skipped selected runs are not treated as the consumer contract:**
   Pytest exits with code 5 when every selected module skips at collection time
   because no runnable tests were collected. The validation includes a passing
   non-Celery sentinel test in the child run, matching a real suite where
   non-Celery tests continue to run while Celery-only tests are skipped.

6. **The selected Celery test set is discovered, not hand-maintained:** The
   validation derives Celery unit and BDD step modules from repository-relative
   glob patterns and asserts each discovered file still contains the
   `pytest.importorskip("celery")` guard. The child pytest output is compared
   with a normalized exact snapshot so skip counts are explicit while
   nondeterministic runtime duration is redacted.

**Static and import-safety validation:**

Type safety is verified by mypy through `make typecheck` over the full source
tree. Optional-dependency import safety is validated by the subprocess-based
tests in `src/falcon_correlate/unittests/test_optional_celery_dependency.py`,
which assert that `falcon_correlate` and `falcon_correlate.celery` load without
error when `celery` is unavailable. The separate issue #48 regression test
checks that imports do not register Celery signal receivers. No
`trybuild`-style compile-time artefacts are produced; this is a Python project,
and the equivalent guarantees are provided by static type checking and
subprocess validation.

**Files created/modified:**

- `src/falcon_correlate/unittests/test_optional_celery_dependency.py` — Added
  missing-Celery import-safety and pytest skip validation.
- `docs/users-guide.md` — Clarified behaviour when the Celery extra is not
  installed.
- `docs/roadmap.md` — Marked roadmap item 4.2.4 complete.

### A.12. Response-header echo behaviour (Task 3.1.1)

**Decision:** When `echo_header_in_response` is enabled, `process_response`
copies the resolved correlation ID into the configured response header before
cleanup only when the request has a middleware-owned `correlation_id_var` reset
token. The middleware uses the same `header_name` for both directions. If the
response already contains that header, the middleware overwrites it with the
resolved correlation ID. When `echo_header_in_response` is disabled, the
response header is left untouched.

**Rationale:**

1. **Clear user contract:** The response mirrors the request correlation ID
   when echoing is enabled, which makes it easy to inspect traffic with
   familiar HTTP tooling.

2. **Single source of configuration:** Reusing `header_name` keeps incoming and
   outgoing header handling aligned and avoids separate configuration that
   could drift.

3. **Safe cleanup on failure:** Response-header echoing happens before the
   request-scoped `ContextVar` reset, and cleanup still runs if header
   assignment raises an exception.

4. **Predictable overrides:** Overwriting any pre-existing response header with
   the same name avoids ambiguity about which correlation ID the client should
   trust.

5. **Middleware ownership:** Gating echoing on the reset token created during
   `process_request` prevents Falcon's response hook from returning a
   pre-existing `req.context.correlation_id` that bypassed the middleware's
   trusted-source and validation rules.

### A.13. Public API docstring completeness (Task 6.1.1)

**Decision:** Public and internal package APIs use NumPy-style docstrings whose
signature sections are validated by Ruff `DOC`. Exported module-level values
use inline attribute docstrings, and deterministic offline examples are run as
doctests through `make test`. The complete convention is recorded in
[ADR-003: docstring completeness and doctest gates](adrs/adr-0003-docstring-completeness-and-doctest-gates.md).

**Rationale:**

1. **Complementary checks:** Interrogate proves that docstrings exist, Ruff
   `DOC` checks that `Parameters`, `Returns`, `Yields`, and `Raises` sections
   correspond to implementations, and the public-export test checks values that
   runtime introspection cannot associate with attribute docstrings.

2. **Generated-reference readiness:** Inline strings immediately after
   `correlation_id_var`, `user_id_var`, and `RECOMMENDED_LOG_FORMAT` preserve
   documentation in the form expected by future Sphinx `autodata` generation.

3. **Reproducible examples:** Only offline, deterministic examples use doctest
   prompts. Integration examples that require Falcon applications, HTTPX,
   Celery, asynchronous resources, or network access remain non-executable and
   are validated by the corresponding test suites.

4. **Stable tooling:** Ruff is pinned while `DOC` remains a preview rule
   family. The committed Makefile targets provide the same validation path
   locally and in Continuous Integration (CI).

**Key files created/modified:**

- `pyproject.toml` — Enabled Ruff `DOC` checks.
- `Makefile` — Added the doctest gate to `make test`.
- `src/falcon_correlate/middleware_utils.py` — Added inline attribute
  docstrings for the exported context variables and logging format constant.
- `src/falcon_correlate/unittests/test_public_exports.py` — Added public
  callable and attribute-docstring regression checks.
- `docs/adrs/adr-0003-docstring-completeness-and-doctest-gates.md` — Recorded
  the accepted convention and validation architecture.

### A.14. Adapter imports from owning modules (Issue #49, 2026-10-23)

**Decision:** The HTTPX and Celery adapters import shared primitives from the
modules that own them. They do not import from `middleware.py`, which remains
the Falcon middleware orchestration and compatibility re-export layer.

**Rationale:**

1. **Clear ownership:** `httpx.py` imports `DEFAULT_HEADER_NAME` from
   `middleware_config.py` and `correlation_id_var` from `middleware_utils.py`.
   `celery.py` imports `correlation_id_var` from `middleware_utils.py`.
2. **Compatibility:** `middleware.py` continues to re-export
   `DEFAULT_HEADER_NAME`, `correlation_id_var`, and `user_id_var`. Issue #40
   adds the public metrics symbols to the `middleware.py` and package-root
   exports; internal adapters continue importing from each symbol's owning
   module.
3. **Optional dependency safety:** HTTPX and Celery remain lazily imported, so
   importing the package or adapter module does not require the corresponding
   optional dependency.
4. **Boundary validation:** Static AST tests reject adapter imports from
   `middleware.py` and verify public primitive identity. Blocked-HTTPX
   subprocess tests check package and adapter imports without HTTPX installed.

### A.15. Configuration factory ownership (Issue #36, 2026-10-25)

**Decision:** The middleware base preserves the public individual keyword
interface and checks the conflict between `config` and individual options
before delegating those options to `CorrelationIDConfig.from_kwargs`. The
factory owns unknown-key validation and normalization, using the typed
`**kwargs: typ.Unpack[CorrelationIDConfigKwargs]` signature to return a
validated configuration.

**Rationale:**

1. **Compatibility:** Existing keyword calls to the middleware constructors
   remain available.
2. **Single validation owner:** Unknown-key checks and option normalization
   belong to the factory that constructs the validated configuration.
3. **Conflict precedence:** The middleware base rejects simultaneous `config`
   and individual options before factory delegation.
