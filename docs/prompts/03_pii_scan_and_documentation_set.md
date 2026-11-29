---
id: P-003
date: 2026-11-27
project: Agents / bank-statement-etl
status: active
---

# P-003: Description column PII scan, and design documentation set (verbatim)

> Description need not be hashed. But the contents should be examined for general PII data including other application specific or user specified words or patterns included in configuration file. Please update prompt and project artifacts.
>
> Please add below documentation under a folder Documentation in project artifacts . The goal is for review by other agents or human review for design flaws , security flaws that were fixed in later software updates. The documentation should also list the software versions of the tools  integrated.
>
> * System Architecture Document (SAD). Provides a high-level blueprint of the entire software system, including servers, databases, and external integrations.
> * High-Level Design (HLD). Outlines the macro-level structure of the application, covering module relationships, database design (where ER diagrams live), and overall data flow (where DFDs live).
> * Low-Level Design (LLD). Translates the HLD into granular, component-level blueprints that developers use directly to write code.
> * Software Requirements Specification (SRS). Focuses primarily on what the system should do before design begins, though it often includes early conceptual diagrams like Use Case diagrams and Level-0 DFDs.
>
> Common Software Design Diagrams & Artifacts
> Aside from DFDs and ER diagrams, teams regularly use several other standard modeling tools—most notably under the Unified Modeling Language (UML) and C4 Model frameworks:
> Structural & Data Diagrams (How the system is built)
>
> * Class Diagram. Shows the object-oriented structure of the code, including classes, attributes, methods, and inheritance relationships.
> * Component Diagram. Illustrates how software components (such as APIs, libraries, and services) are wired together to form larger systems.
> * Deployment Diagram. Maps the physical hardware or cloud infrastructure (servers, containers, load balancers) where the software runs.
> * Database Schema. A detailed technical table layout derived from an ER diagram, specifying exact data types, primary/foreign keys, and indexes.
>
> Behavioral & Interaction Diagrams (How the system works)
>
> * Use Case Diagram. Captures functional requirements by showing how different user roles (actors) interact with system features.
> * Sequence Diagram. Details the exact step-by-step order in which objects, services, or APIs send messages to each other over time.
> * Activity Diagram / Flowchart. Maps out business logic, conditional branching (`if/else`), and step-by-step workflows.
> * State Machine Diagram. Tracks the different lifecycle states an object can be in (e.g., an order moving from Pending to Paid to Shipped) and what triggers those transitions.
