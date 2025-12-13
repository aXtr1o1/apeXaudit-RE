#!/usr/bin/env python3
"""
Script to clean up database - remove all calls except Lakshmi's calls
"""
import sqlite3
import sys

def cleanup_database(keep_agent='Lakshmi'):
    """Remove all deal reviews and related data except for the specified agent"""
    conn = sqlite3.connect('deal_reviews.db')
    cursor = conn.cursor()
    
    try:
        # First, get all deal_ids that are NOT for the specified agent
        cursor.execute('''
            SELECT deal_id 
            FROM deal_reviews 
            WHERE sales_rep != ? OR sales_rep IS NULL
        ''', (keep_agent,))
        
        deal_ids_to_delete = [row[0] for row in cursor.fetchall()]
        
        if not deal_ids_to_delete:
            print(f"No records found to delete. All records are for {keep_agent}.")
            return
        
        print(f"Found {len(deal_ids_to_delete)} deals to delete (not for {keep_agent})")
        
        # Delete from child tables first (to respect foreign key constraints)
        # Delete criteria scores
        placeholders = ','.join(['?'] * len(deal_ids_to_delete))
        cursor.execute(f'''
            DELETE FROM deal_criteria_scores 
            WHERE deal_id IN ({placeholders})
        ''', deal_ids_to_delete)
        criteria_deleted = cursor.rowcount
        print(f"Deleted {criteria_deleted} criteria score records")
        
        # Delete comments
        cursor.execute(f'''
            DELETE FROM deal_comments 
            WHERE deal_id IN ({placeholders})
        ''', deal_ids_to_delete)
        comments_deleted = cursor.rowcount
        print(f"Deleted {comments_deleted} comment records")
        
        # Delete from analysis_cache if deal_id exists
        cursor.execute(f'''
            DELETE FROM analysis_cache 
            WHERE deal_id IN ({placeholders})
        ''', deal_ids_to_delete)
        cache_deleted = cursor.rowcount
        print(f"Deleted {cache_deleted} analysis cache records")
        
        # Finally, delete from deal_reviews
        cursor.execute(f'''
            DELETE FROM deal_reviews 
            WHERE deal_id IN ({placeholders})
        ''', deal_ids_to_delete)
        deals_deleted = cursor.rowcount
        print(f"Deleted {deals_deleted} deal review records")
        
        # Also delete any records where sales_rep is NULL or empty
        cursor.execute('''
            DELETE FROM deal_reviews 
            WHERE sales_rep IS NULL OR sales_rep = ''
        ''')
        null_deleted = cursor.rowcount
        if null_deleted > 0:
            print(f"Deleted {null_deleted} records with NULL or empty sales_rep")
        
        conn.commit()
        print(f"\nCleanup complete! Kept only {keep_agent}'s calls.")
        
        # Show remaining count
        cursor.execute('SELECT COUNT(*) FROM deal_reviews WHERE sales_rep = ?', (keep_agent,))
        remaining = cursor.fetchone()[0]
        print(f"Remaining records for {keep_agent}: {remaining}")
        
    except Exception as e:
        conn.rollback()
        print(f"Error during cleanup: {e}")
        sys.exit(1)
    finally:
        conn.close()

if __name__ == '__main__':
    agent = sys.argv[1] if len(sys.argv) > 1 else 'Lakshmi'
    print(f"Cleaning up database - keeping only {agent}'s calls...")
    cleanup_database(agent)

