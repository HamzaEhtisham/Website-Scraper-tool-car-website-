import aiohttp
import asyncio
from bs4 import BeautifulSoup
import json
import os
import time
import itertools
import threading
import sys
import re
from urllib.parse import urljoin, urlparse

# Function to fetch all brands from the main page
async def get_brands(session, url):
    try:
        async with session.get(url) as response:
            response.raise_for_status()
            soup = BeautifulSoup(await response.text(), 'html.parser')
            brands = {}

            # Find all brand links - they appear to be direct text links in the content
            # Based on the content, brands are listed as plain text or links
            brand_links = soup.find_all('a', href=True)
            
            for link in brand_links:
                href = link.get('href', '')
                text = link.text.strip()
                
                # Look for brand links that go to /en/make/ or similar patterns
                if (href.startswith('/en/') and 
                    len(text) > 1 and 
                    not any(skip in text.lower() for skip in ['home', 'catalog', 'login', 'register', 'api', 'wiki']) and
                    not href.startswith('/en/allbrands') and
                    text.replace('-', '').replace('&', '').replace('.', '').isalpha()):
                    
                    brand_url = "https://www.auto-data.net" + href
                    brands[text.lower()] = {"name": text, "url": brand_url}
            
            # Also try to extract brands from text content (as they appear in the provided content)
            content_text = soup.get_text()
            
            # Known brands from the content - let's add them manually if not found via links
            known_brands = [
                'Abarth', 'AC', 'Acura', 'Aion', 'Alfa Romeo', 'Alpine', 'Aston Martin', 'Audi', 'Bentley', 
                'BMW', 'Bugatti', 'Buick', 'Cadillac', 'Chevrolet', 'Chrysler', 'Citroen', 'Dacia', 
                'Ferrari', 'Fiat', 'Ford', 'Genesis', 'Honda', 'Hyundai', 'Infiniti', 'Jaguar', 'Jeep', 
                'Kia', 'Lamborghini', 'Lancia', 'Land Rover', 'Lexus', 'Lincoln', 'Lotus', 'Maserati', 
                'Maybach', 'Mazda', 'McLaren', 'Mercedes-Benz', 'MG', 'Mini', 'Mitsubishi', 'Nissan', 
                'Opel', 'Pagani', 'Peugeot', 'Porsche', 'RAM', 'Renault', 'Rolls-Royce', 'Seat', 
                'Skoda', 'Subaru', 'Suzuki', 'Tesla', 'Toyota', 'Volkswagen', 'Volvo'
            ]
            
            for brand in known_brands:
                if brand.lower() not in brands:
                    # Create brand URL based on common pattern
                    brand_url = f"https://www.auto-data.net/en/{brand.lower().replace(' ', '-').replace('-benz', '-benz')}-models"
                    brands[brand.lower()] = {"name": brand, "url": brand_url}

            print(f"Total brands found: {len(brands)}")
            return brands
    except Exception as e:
        print(f"Failed to retrieve the webpage. Error: {e}")
        return None

# Function to scrape comprehensive model details
async def scrape_brand_models(session, brand_url):
    try:
        async with session.get(brand_url) as response:
            response.raise_for_status()
            soup = BeautifulSoup(await response.text(), 'html.parser')
            models = []

            # Strategy 1: Look for model containers with detailed info
            model_containers = soup.find_all(['div', 'table', 'tr', 'td'], class_=True)
            for container in model_containers:
                links = container.find_all('a', href=True)
                for link in links:
                    href = link.get('href', '')
                    # More comprehensive URL pattern matching
                    if ('/en/' in href and 
                        any(pattern in href.lower() for pattern in ['model', 'serie', 'generation']) and
                        href not in ['/en/', '/en']):
                        
                        model_name = link.text.strip()
                        if model_name and len(model_name) > 2 and not model_name.isdigit():
                            model_url = urljoin("https://www.auto-data.net", href)
                            
                            # Extract additional model info from container
                            model_info = {
                                "model": model_name,
                                "url": model_url,
                                "description": "",
                                "years": "",
                                "category": ""
                            }
                            
                            # Try to get years or additional info from parent elements
                            parent = link.parent
                            if parent:
                                text = parent.get_text(strip=True)
                                # Extract years (e.g., "2010-2020", "since 2015")
                                year_match = re.search(r'(\d{4}(?:-\d{4})?|since \d{4})', text)
                                if year_match:
                                    model_info["years"] = year_match.group(1)
                                
                                # Get full description
                                model_info["description"] = text[:200] if len(text) > len(model_name) else ""
                            
                            models.append(model_info)

            # Strategy 2: Direct link scanning with pattern matching
            if len(models) < 3:  # If we didn't find enough models
                print("Trying direct link scanning...")
                all_links = soup.find_all('a', href=True)
                for link in all_links:
                    href = link.get('href', '')
                    text = link.text.strip()
                    
                    # More aggressive pattern matching
                    if (('/en/' in href and len(text) > 2 and 
                         any(keyword in href.lower() for keyword in ['model', 'generation', 'serie']) and
                         not any(skip in text.lower() for skip in ['home', 'news', 'contact', 'about']))):
                        
                        model_url = urljoin("https://www.auto-data.net", href)
                        model_info = {
                            "model": text,
                            "url": model_url,
                            "description": "",
                            "years": "",
                            "category": ""
                        }
                        models.append(model_info)

            # Remove duplicates and clean data
            seen_urls = set()
            seen_names = set()
            unique_models = []
            
            for model in models:
                if (model['url'] not in seen_urls and 
                    model['model'].lower() not in seen_names and
                    len(model['model']) > 2):
                    seen_urls.add(model['url'])
                    seen_names.add(model['model'].lower())
                    unique_models.append(model)

            print(f"Models found: {len(unique_models)}")
            return unique_models[:50]  # Limit to prevent overwhelming requests
            
    except Exception as e:
        print(f"Failed to retrieve brand webpage. Error: {e}")
        return []

# Function to scrape all generations of a given model
async def scrape_model_generations(session, model_url):
    try:
        async with session.get(model_url) as response:
            response.raise_for_status()
            soup = BeautifulSoup(await response.text(), 'html.parser')
            generations = []

            # Extract brand name from URL to filter out unrelated links
            brand_name = model_url.split('/')[-2].split('-')[0] if '/' in model_url else ''
            
            # Look for generation links that are actually related to this model
            generation_links = soup.find_all('a', href=True)
            for link in generation_links:
                href = link.get('href', '')
                text = link.text.strip()
                
                # Only include links that:
                # 1. Contain 'generation' in URL
                # 2. Are related to the same brand
                # 3. Don't link to other brands
                if (href.startswith('/en/') and 
                    'generation' in href and 
                    brand_name in href and
                    not any(other_brand in href for other_brand in ['genesis-brand', 'volkswagen-brand', 'bmw-brand', 'audi-brand']) and
                    text and len(text) > 1 and
                    not text.lower() in ['genesis', 'volkswagen', 'bmw', 'audi', 'mercedes-benz']):
                    
                    generation_url = "https://www.auto-data.net" + href
                    generations.append({"name": text, "url": generation_url})
            
            # Remove duplicates
            seen = set()
            unique_generations = []
            for gen in generations:
                if gen['url'] not in seen:
                    seen.add(gen['url'])
                    unique_generations.append(gen)

            print(f"Generations found for model: {len(unique_generations)}")
            return unique_generations
    except Exception as e:
        print(f"Failed to retrieve the model webpage. Error: {e}")
        return []

# Function to scrape detailed specifications for a single variant
async def scrape_variant_details(session, variant_url):
    try:
        async with session.get(variant_url) as response:
            response.raise_for_status()
            soup = BeautifulSoup(await response.text(), 'html.parser')
            detailed_specs = {}

            # Extract from "Full specifications" section - this is where all the detailed data is
            full_specs_section = soup.find('div', string=re.compile(r'Full specifications', re.I))
            if not full_specs_section:
                full_specs_section = soup.find(string=re.compile(r'Full specifications', re.I))
                if full_specs_section:
                    full_specs_section = full_specs_section.parent

            # Look for specification sections by headings
            spec_headings = [
                'General information', 'Performance specs', 'Engine specs', 
                'Space, Volume and weights', 'Dimensions', 'Drivetrain, brakes and suspension specs'
            ]
            
            for heading in spec_headings:
                heading_element = soup.find(string=re.compile(heading, re.I))
                if heading_element:
                    # Find the parent container
                    container = heading_element
                    for _ in range(5):  # Go up to 5 levels to find the container
                        if container.parent:
                            container = container.parent
                            # Look for table rows after this heading
                            rows = container.find_all('tr')
                            if rows:
                                break
                    
                    # Extract data from rows
                    if hasattr(container, 'find_all'):
                        rows = container.find_all('tr')
                        for row in rows:
                            cells = row.find_all(['td', 'th'])
                            if len(cells) == 2:
                                key = cells[0].get_text(strip=True)
                                value = cells[1].get_text(strip=True)
                                if key and value and key not in detailed_specs:
                                    detailed_specs[key] = value

            # Also extract from any tables present
            all_tables = soup.find_all('table')
            for table in all_tables:
                rows = table.find_all('tr')
                for row in rows:
                    cells = row.find_all(['td', 'th'])
                    if len(cells) == 2:
                        key = cells[0].get_text(strip=True)
                        value = cells[1].get_text(strip=True)
                        if key and value and key not in detailed_specs:
                            detailed_specs[key] = value

            # Extract from definition lists if present
            dl_lists = soup.find_all('dl')
            for dl in dl_lists:
                dt_elements = dl.find_all('dt')
                dd_elements = dl.find_all('dd')
                for dt, dd in zip(dt_elements, dd_elements):
                    key = dt.get_text(strip=True)
                    value = dd.get_text(strip=True)
                    if key and value and key not in detailed_specs:
                        detailed_specs[key] = value

            # Extract from any div or span elements with colon-separated content
            all_elements = soup.find_all(['div', 'span', 'p'])
            for element in all_elements:
                text = element.get_text(strip=True)
                if ':' in text and len(text.split(':')) == 2:
                    key, value = text.split(':', 1)
                    key = key.strip()
                    value = value.strip()
                    if key and value and len(key) > 2 and len(value) > 0 and key not in detailed_specs:
                        detailed_specs[key] = value

            return detailed_specs
    except Exception as e:
        print(f"Error scraping variant details: {e}")
        return {}

# Function to parse and categorize specifications intelligently
def parse_specifications(specs_dict):
    categorized = {
        "engine_specs": {},
        "performance": {},
        "dimensions": {},
        "fuel_consumption": {},
        "transmission": {},
        "drivetrain": {},
        "suspension": {},
        "brakes": {},
        "wheels_tires": {},
        "safety": {},
        "comfort_convenience": {},
        "exterior": {},
        "interior": {},
        "other_specs": {}
    }
    
    for key, value in specs_dict.items():
        key_lower = key.lower()
        
        # Engine specifications
        if any(term in key_lower for term in ['engine', 'cylinder', 'displacement', 'valve', 'fuel system', 'aspiration', 'turbo', 'supercharg', 'injection', 'compression', 'bore', 'stroke', 'rpm']):
            categorized["engine_specs"][key] = value
        # Performance
        elif any(term in key_lower for term in ['power', 'torque', 'acceleration', 'top speed', 'maximum speed', '0-60', '0-100', 'quarter mile', 'hp', 'bhp', 'ps', 'kw', 'nm', 'lb-ft']):
            categorized["performance"][key] = value
        # Dimensions
        elif any(term in key_lower for term in ['length', 'width', 'height', 'wheelbase', 'weight', 'capacity', 'volume', 'ground clearance', 'turning', 'cargo', 'trunk', 'boot', 'curb weight', 'gross weight', 'payload']):
            categorized["dimensions"][key] = value
        # Fuel consumption
        elif any(term in key_lower for term in ['consumption', 'mpg', 'l/100km', 'fuel', 'emission', 'co2', 'range', 'tank', 'efficiency', 'combined', 'city', 'highway', 'urban', 'extra-urban']):
            categorized["fuel_consumption"][key] = value
        # Transmission
        elif any(term in key_lower for term in ['transmission', 'gearbox', 'gear', 'speed', 'manual', 'automatic', 'cvt', 'dsg', 'tiptronic', 'clutch']):
            categorized["transmission"][key] = value
        # Drivetrain
        elif any(term in key_lower for term in ['drivetrain', 'drive', 'awd', 'fwd', 'rwd', '4wd', 'front-wheel', 'rear-wheel', 'all-wheel', 'four-wheel']):
            categorized["drivetrain"][key] = value
        # Suspension
        elif any(term in key_lower for term in ['suspension', 'spring', 'shock', 'strut', 'damper', 'stabilizer', 'anti-roll']):
            categorized["suspension"][key] = value
        # Brakes
        elif any(term in key_lower for term in ['brake', 'disc', 'drum', 'caliper', 'abs', 'ebd', 'brake assist']):
            categorized["brakes"][key] = value
        # Wheels and Tires
        elif any(term in key_lower for term in ['wheel', 'tire', 'tyre', 'rim', 'alloy', 'steel wheel']):
            categorized["wheels_tires"][key] = value
        # Safety
        elif any(term in key_lower for term in ['safety', 'airbag', 'seatbelt', 'esp', 'traction', 'stability', 'collision', 'parking', 'sensor', 'camera', 'radar']):
            categorized["safety"][key] = value
        # Comfort and Convenience
        elif any(term in key_lower for term in ['comfort', 'convenience', 'air conditioning', 'climate', 'heated seat', 'cruise control', 'navigation', 'bluetooth', 'usb', 'audio', 'speaker']):
            categorized["comfort_convenience"][key] = value
        # Exterior
        elif any(term in key_lower for term in ['exterior', 'headlight', 'taillight', 'mirror', 'sunroof', 'roof', 'bumper', 'grille', 'spoiler']):
            categorized["exterior"][key] = value
        # Interior
        elif any(term in key_lower for term in ['interior', 'seat', 'upholstery', 'dashboard', 'steering', 'instrument', 'display', 'infotainment']):
            categorized["interior"][key] = value
        else:
            categorized["other_specs"][key] = value
    
    return categorized

# Function to scrape specifications of a given generation (including multiple variants)
async def scrape_generation_specs(session, generation_url):
    try:
        async with session.get(generation_url) as response:
            response.raise_for_status()
            soup = BeautifulSoup(await response.text(), 'html.parser')
            variants = []

            # Strategy 1: Find variant tables
            variant_tables = soup.find_all('table', class_=['carlist', 'table'])
            
            for table in variant_tables:
                rows = table.find_all('tr')
                header_processed = False
                
                for row in rows:
                    if not header_processed:
                        header_processed = True
                        continue

                    # Extract variant name and URL
                    name_cell = row.find(['th', 'td'])
                    if name_cell:
                        variant_name = name_cell.get_text(strip=True)
                        
                        variant_link = name_cell.find('a')
                        if variant_link and 'href' in variant_link.attrs:
                            variant_url = urljoin("https://www.auto-data.net", variant_link['href'])
                            
                            # Get detailed specs for this variant
                            detailed_specs = await scrape_variant_details(session, variant_url)
                            
                            # Parse and categorize all specifications
                            variant_specs = parse_specifications(detailed_specs)
                            variant_specs["variant_name"] = variant_name
                            variant_specs["url"] = variant_url
                            
                            # Also extract basic specs from table cells and add to appropriate categories
                            cells = row.find_all(['td', 'th'])
                            if len(cells) > 1:
                                specs_text = cells[1].get_text(strip=True)
                                if specs_text:
                                    # Parse common specifications from the summary
                                    if 'Maximum speed' in specs_text:
                                        speed_match = re.search(r'Maximum speed[:\s]*([\d.]+\s*km/h[^\n]*)', specs_text)
                                        if speed_match:
                                            variant_specs["performance"]["Maximum Speed"] = speed_match.group(1)
                                    
                                    if '0-100' in specs_text:
                                        accel_match = re.search(r'0-100[^:]*:[\s]*([\d.]+\s*sec[^\n]*)', specs_text)
                                        if accel_match:
                                            variant_specs["performance"]["0-100 km/h"] = accel_match.group(1)
                                    
                                    if 'Fuel consumption' in specs_text:
                                        fuel_match = re.search(r'Fuel consumption[:\s]*([\d.]+\s*l/100\s*km[^\n]*)', specs_text)
                                        if fuel_match:
                                            variant_specs["fuel_consumption"]["Combined Consumption"] = fuel_match.group(1)
                                    
                                    if 'Engine displacement' in specs_text:
                                        disp_match = re.search(r'Engine displacement[:\s]*([\d.]+\s*l[^\n]*)', specs_text)
                                        if disp_match:
                                            variant_specs["engine_specs"]["Engine Displacement"] = disp_match.group(1)
                            
                            if variant_name and len(variant_name) > 1:
                                variants.append(variant_specs)

            # Strategy 2: If no variants found, look for direct specifications
            if not variants:
                print("No variant table found, extracting general specifications...")
                general_specs_raw = {}
                
                # Extract any available specifications
                all_tables = soup.find_all('table')
                for table in all_tables:
                    rows = table.find_all('tr')
                    for row in rows:
                        cells = row.find_all(['th', 'td'])
                        if len(cells) >= 2:
                            key = cells[0].get_text(strip=True)
                            value = cells[1].get_text(strip=True)
                            if key and value:
                                general_specs_raw[key] = value
                
                if general_specs_raw:
                    general_specs = parse_specifications(general_specs_raw)
                    general_specs["variant_name"] = "General Specifications"
                    general_specs["url"] = generation_url
                    variants.append(general_specs)

            return variants if variants else []
            
    except Exception as e:
        print(f"Failed to retrieve generation webpage. Error: {e}")
        return []

# Function to scrape all specifications of each generation of models
async def scrape_all_generations_specs(session, model_data):
    try:
        tasks = []
        task_mappings = []  # To keep track of which task belongs to which model/generation
        
        for model in model_data["models"]:
            print(f"Scraping specifications for model: {model['model']}")
            model["generations_details"] = []

            for generation_info in model["generations"]:
                generation_name = generation_info["name"]
                generation_url = generation_info["url"]
                print(f"Scraping specifications for generation: {generation_name}")

                # Create a task for scraping specifications for the generation
                task = scrape_generation_specs(session, generation_url)
                tasks.append(task)
                task_mappings.append((model, generation_info))  # Store model and generation info

        # Gather all tasks and wait for them to complete
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Process results and map them back to the correct model and generation
        for (model, generation_info), variants in zip(task_mappings, results):
            if variants and not isinstance(variants, Exception):
                generation_data = {
                    "generation": generation_info["name"],
                    "url": generation_info["url"],
                    "variants": variants
                }
                model["generations_details"].append(generation_data)
            elif isinstance(variants, Exception):
                print(f"Error processing generation {generation_info['name']}: {variants}")

        return model_data
    except Exception as e:
        print(f"An error occurred while scraping generation specifications. Error: {e}")
        return None

# Animated loading spinner
def loading_spinner(stop_event, message="Processing"):
    spinner_chars = itertools.cycle(['|', '/', '-', '\\'])
    while not stop_event.is_set():
        sys.stdout.write(f"\r{message}... {next(spinner_chars)}")
        sys.stdout.flush()
        time.sleep(0.1)
    sys.stdout.write(f"\r{message}... Done!\n")
    sys.stdout.flush()

# Function to run task with spinner animation
async def run_with_spinner(task, message):
    stop_event = threading.Event()
    spinner_thread = threading.Thread(target=loading_spinner, args=(stop_event, message))
    spinner_thread.start()
    
    try:
        result = await task
        return result
    finally:
        stop_event.set()
        spinner_thread.join()

# Function to save data to a JSON file
def save_to_json(data, filename):
    with open(filename, 'w') as json_file:
        json.dump(data, json_file, indent=4)
    print(f"Data saved to {os.path.abspath(filename)}")

# Main function
async def main():
    main_url = "https://www.auto-data.net/en/allbrands"
    
    async with aiohttp.ClientSession() as session:
        # Fetch all brands with animation
        print("\n🚗 Starting web scraper with enhanced animations...")
        brands = await run_with_spinner(
            get_brands(session, main_url), 
            "Fetching all available brands"
        )
        
        if brands:
            # Display all available brands
            print("\n📋 Available Brands:")
            print("=" * 50)
            
            # Sort brands alphabetically and display in columns
            brand_names = sorted(brands.keys())
            columns = 4
            for i in range(0, len(brand_names), columns):
                row = brand_names[i:i+columns]
                formatted_row = [f"{name.capitalize():15}" for name in row]
                print("  ".join(formatted_row))
            
            print("=" * 50)
            print(f"\n💡 Total brands available: {len(brands)}")
            print("\n🔍 Enter the brand name from the list above:")
            
            # Get user input after showing brands
            brand_name_input = input("➤ Brand name: ").strip().lower()
            
            # Validate input
            while brand_name_input not in brands and brand_name_input != "":
                print(f"\n❌ '{brand_name_input}' not found in the list.")
                print("💡 Please enter a valid brand name from the list above.")
                brand_name_input = input("➤ Brand name: ").strip().lower()
            
            if brand_name_input == "":
                print("\n⚠️  No brand selected. Exiting...")
                return
            # Match the user-input brand name
            if brand_name_input in brands:
                brand_info = brands[brand_name_input]
                brand_name = brand_info["name"]
                brand_url = brand_info["url"]
                print(f"\n✅ Found brand: {brand_name}")

                # Scrape all models of the brand with animation
                models = await run_with_spinner(
                    scrape_brand_models(session, brand_url),
                    f"Scraping models for {brand_name}"
                )
                
                if models:
                    brand_data = {"brand": brand_name, "models": []}
                    print(f"\n📋 Found {len(models)} models. Collecting generation data...")
                    
                    # Create tasks for scraping generations
                    tasks = []
                    for model in models:
                        tasks.append(scrape_model_generations(session, model['url']))

                    # Gather all generation tasks with animation
                    generations_results = await run_with_spinner(
                        asyncio.gather(*tasks),
                        "Scraping generations for all models"
                    )

                    # Process results
                    for model, generations in zip(models, generations_results):
                        if generations:
                            model_data = {
                                "model": model['model'],
                                "url": model['url'],
                                "generations": generations
                            }
                            brand_data["models"].append(model_data)
                            print(f"  ✓ {model['model']}: {len(generations)} generations")

                    # Scrape all specifications for each generation with animation
                    print("\n🔍 Now scraping detailed specifications...")
                    brand_data_with_specs = await run_with_spinner(
                        scrape_all_generations_specs(session, brand_data),
                        "Gathering detailed specifications"
                    )

                    # Check if brand_data_with_specs is not None
                    if brand_data_with_specs:
                        print("\n🎉 Scraping completed successfully!")
                        print("\n📊 Data Summary:")
                        total_models = len(brand_data_with_specs["models"])
                        total_generations = sum(len(model.get("generations_details", [])) for model in brand_data_with_specs["models"])
                        print(f"  • Brand: {brand_name}")
                        print(f"  • Models: {total_models}")
                        print(f"  • Generations: {total_generations}")

                        # Save the data to a JSON file
                        if brand_data_with_specs["models"]:
                            filename = f"{brand_name}_data_with_specs.json"
                            save_to_json(brand_data_with_specs, filename)
                            print(f"\n💾 Data successfully saved to: {filename}")
                        else:
                            print("\n⚠️  No data to save.")
                    else:
                        print("\n❌ Failed to scrape generation specifications.")
                else:
                    print(f"\n❌ No models found for brand: {brand_name}")
            else:
                print(f"\n❌ Brand name '{brand_name_input}' not found.")
                print("\n💡 Tip: Try searching for partial brand names (e.g., 'bmw', 'audi', 'mercedes')")
        else:
            print("\n❌ Failed to retrieve brand list.")

# Run the main function with a timeout
if __name__ == "__main__":
    start_time = time.time()
    try:
        asyncio.run(main())
    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        elapsed_time = time.time() - start_time
        print(f"Elapsed time: {elapsed_time:.2f} seconds")
        if elapsed_time > 10:
            print("Warning: The scraping process took longer than 10 seconds.")